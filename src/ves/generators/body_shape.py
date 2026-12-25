"""Closed master body from named feature lines.

Each feature line runs along the left side of the body and gives y and z at every station. A
section passes through all lines at its station, with a curve between neighbours, and the outer
body is a row of smooth lofts through the sections. A line marked as a crease stays a sharp edge
along the whole body. A line that the blueprint holds, for example a traced one, replaces the
assumed line of the same name; nothing else changes.

The surface between two neighbouring lines is a named region, so a later step can split panels
from this same master.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, NamedTuple

from ves.generators.blueprint import FEATURE_LINES
from ves.generators.curves import Curve, Knot, interpolate, spread, through
from ves.generators.inputs import Inputs, MissingInput
from ves.outline import chords

if TYPE_CHECKING:
    from ves.generators.outlines import Cut, Traced

REGIONS = {
    "underside": ("rocker", "rocker"),
    "rocker_panel": ("rocker", "lower_crease"),
    "side_panel": ("lower_crease", "shoulder"),
    "shoulder_band": ("shoulder", "glass_base"),
    "side_glass_band": ("glass_base", "roof_rail"),
    "top": ("roof_rail", "centre"),
}
# How far a section swells outward between two lines, as a share of the distance between them.
SWELL = {
    "rocker_panel": 0.08,
    "side_panel": -0.01,  # Slightly hollow, so that the shoulder reads as a ridge.
    "shoulder_band": 0.07,
    "side_glass_band": 0.03,
}
ARCH_MM = 40.0  # Room between a tyre and its arch.
PANEL_GAP_MM = 3.0  # Between two parts, measured along the skin.
GAP_TOLERANCE_MM = 0.5


class Gap(NamedTuple):
    """Between a panel and its neighbours. `rule` is the build rule that says so."""

    width: float = PANEL_GAP_MM
    tolerance: float = GAP_TOLERANCE_MM
    rule: str | None = None
    words: str = ""  # What the rules say, for a person.


WALL = 30.0  # The floor structure must fit inside it, so both generators use this value.
# A loft through few, evenly spaced sections stays closest to the lines; many make it wobble.
SPACING = 300.0
LONGEST = 2400.0  # Nine sections cannot hold the lines of a longer loft closely enough.
OVERRUN = 25.0  # The lofts reach past the ends, so that the rounded end surface cuts them whole.
MEASURED = "Measured on the"  # Begins the reason of a value that a drawing gives.
LOWEST_BELT = 0.4  # Of the height above the ground clearance.
SHAPE = "No drawing shows it; a plain proportion is used"
DESIGN = "Generator design value; no blueprint field covers it"


@dataclass(frozen=True)
class Line:
    y: Curve
    z: Curve
    crease: bool
    traced: bool


@dataclass(frozen=True)
class BodyShape:
    """Everything the recipe and the checks need, with VES axes throughout."""

    lines: dict[str, Line]
    nose: float
    tail: float
    spans: list[list[float]]  # Stations of each loft. Neighbours share their end station.
    windshield: tuple[tuple[float, float], tuple[float, float]] | None  # (x, z) bottom, top.
    backlight: tuple[tuple[float, float], tuple[float, float]] | None
    cab_end: float  # Rearmost station of the cabin.
    roof_end: tuple[float, float] | None = None  # (x, z), only when the cabin ends at the tail.
    openings: dict[str, tuple[float, float, float]] = field(default_factory=dict)  # On the skin.
    panels: dict[str, list[tuple[float, float, float]]] = field(
        default_factory=dict
    )  # On the skin.
    accents: dict[str, list[tuple[float, float, float]]] = field(default_factory=dict)  # Crests.
    cuts: list[Cut] = field(default_factory=list)  # Traced openings.
    joined: dict[tuple[str, str], float] = field(default_factory=dict)
    room: dict[str, float] = field(default_factory=dict)  # From their middle to their edge.
    uneven: dict[str, float] = field(default_factory=dict)  # Openings traced across the centre.
    halves: dict[str, float] = field(default_factory=dict)  # Where a half ends beside the centre.
    # Openings drawn in two views: the largest distance between both edges, and where that is.
    apart: dict[str, tuple[float, tuple[float, float, float]]] = field(default_factory=dict)
    # Openings in the tail that were joined to one from above: its name, the width of the bar left
    # out, how much wider the opening in the tail is on each side, and where.
    bars: dict[str, tuple[str, float, float, tuple[float, float, float]]] = field(
        default_factory=dict
    )
    # Height and slopes of the built skin at places of the panel lines, once somebody looked.
    relief: dict[str, tuple[float, float, float]] = field(default_factory=dict)
    # Cuts square to the skin, by the ID of their step: how to make each with fewer points.
    coarser: dict[str, Callable[[float], dict]] = field(default_factory=dict)
    seams: list = field(default_factory=list)  # Panels that are parts of their own.
    closed_by: dict[str, str] = field(default_factory=dict)  # Opening to the panel that counts.
    twice: dict[str, tuple] = field(default_factory=dict)  # Unused line to the one used, itself.
    overlap: dict[tuple[str, str], tuple] = field(default_factory=dict)  # Depth and place.
    unusable: list = field(default_factory=list)  # Panel lines that nothing can be cut along.
    narrow: dict[tuple[str, str], float] = field(default_factory=dict)  # Skin between two panels.
    added: list = field(default_factory=list)  # Pieces of skin that are welded to the body.
    arches: dict[str, tuple[float, float, float]] = field(default_factory=dict)  # x, z, radius.
    inside: dict[str, tuple[float, float, float]] = field(
        default_factory=dict
    )  # Places on floor and wheel housings that an opening from above must leave alone.
    floors: list[Curve] = field(default_factory=list)  # Upper side of the body's own floor.
    traced: Traced | None = None  # Set when a side outline shapes the body.

    def at(self, name: str, x: float) -> tuple[float, float]:
        """y and z of a line. Just past the nose or tail it runs straight on."""
        line, inside = self.lines[name], min(max(x, self.tail), self.nose)
        y, z = line.y(inside), line.z(inside)
        if x != inside:
            near = inside + math.copysign(10, inside - x)
            share = (x - inside) / (inside - near)
            y, z = y + (y - line.y(near)) * share, z + (z - line.z(near)) * share
        return y, z


def _traced(line) -> Line:
    xs = [p[0] for p in reversed(line.points)]
    ys = [p[1] for p in reversed(line.points)]
    zs = [p[2] for p in reversed(line.points)]
    return Line(
        lambda x: interpolate(xs, ys, x), lambda x: interpolate(xs, zs, x), line.crease, True
    )


def _largest_window(bp, lowest: float) -> tuple[str, float] | None:
    """Name and lower edge of the longest window in the side view. A door reaches further down."""
    windows = [
        (
            max(x for x, _ in o.points) - min(x for x, _ in o.points),
            name,
            min(z for _, z in o.points),
        )
        for name, o in bp.traced("opening", "side").items()
        if o.basis != "proposed" and min(z for _, z in o.points) > lowest
    ]
    return max(windows)[1:] if windows else None


def shape(inputs: Inputs) -> BodyShape:
    bp = inputs.blueprint
    step = "body"
    front_axle, rear_axle = inputs.axles(step)
    front, rear, width, height, clearance = inputs.require(
        step,
        "front_overhang",
        "rear_overhang",
        "body_width",
        "height",
        "ground_clearance",
    )
    if bp.body_type is None:
        raise MissingInput(step, ["body_type"])
    base_x, base_z = inputs.require(step, "windshield_base.x", "windshield_base.z")
    head_x, head_z = inputs.require(step, "a_pillar_top.x", "a_pillar_top.z")
    nose, tail = front_axle + front, rear_axle - rear
    side_width = inputs.find("side_width")
    half = (side_width or width) / 2

    peak_x = inputs.get("roof_peak.x", (head_x * 2 + tail) / 3, SHAPE)
    peak_z = inputs.get("roof_peak.z", height, "Taken from the overall height")
    belt, seen = clearance + 0.62 * (height - clearance), SHAPE
    if (window := _largest_window(bp, clearance + LOWEST_BELT * (height - clearance))) is not None:
        name, belt = window
        seen = f"{MEASURED} lower edge of the opening {name}"
    belt = inputs.get("belt_height", belt, seen)
    hood_z = inputs.get("hood_front_height", 0.92 * base_z, SHAPE)
    foot_y = inputs.get("a_pillar_base.y", 0.86 * half, SHAPE)
    foot_z = inputs.get("a_pillar_base.z", base_z, "Level with the windshield base")
    foot_z = inputs.fit(
        "a_pillar_base.z",
        min(foot_z, base_z),
        "It cannot lie above the windshield base",
        "blueprint_contradiction",
    )
    roof_y = inputs.get("roof_width", 1.5 * half, SHAPE) / 2
    hinge_x = inputs.get("rear_closure_hinge.x", tail + 150, SHAPE)
    hinge_z = inputs.get(
        "rear_closure_hinge.z",
        belt if bp.body_type in ("three_box", "pickup") else peak_z - 150,
        SHAPE,
    )
    crown = inputs.assume("roof_crown", 0.4 * (peak_z - head_z), SHAPE)
    drop = inputs.assume("roof_rail_drop", 65.0, SHAPE)

    # Centre line of the upper surface, front to rear.
    top = [
        (nose, hood_z - 45, False),
        (nose - 90, hood_z, True),
        ((nose - 90 + base_x) / 2, (hood_z + base_z) / 2 + 12, False),
        (base_x, base_z, True),
        (head_x, head_z + crown, True),
        (peak_x, peak_z, False),
    ]
    inputs.assume("hood_edge_setback", 90.0, SHAPE)
    if bp.body_type in ("three_box", "pickup"):
        length = inputs.get("roof_length", 0.45 * (head_x - hinge_x), SHAPE)
        # Behind the roof's highest point, and ahead of the hinge with room for a rear window.
        end_x = min(max(head_x - length, hinge_x + 200), peak_x - 150)
        inputs.fit(
            "roof_length",
            head_x - end_x,
            "The roof ends at least 150 mm behind its highest point and, if there is room, "
            "200 mm ahead of the rear hinge",
            "blueprint_contradiction" if head_x - length < hinge_x else "generator_limit",
        )
        end_z = inputs.assume("roof_end_z", peak_z - 45, SHAPE)
        if bp.body_type == "pickup":
            foot = (end_x - inputs.assume("cab_back_slope", 130.0, SHAPE), hinge_z)
        else:
            foot = (
                inputs.get("backlight_base.x", end_x + 0.5 * (hinge_x - end_x), SHAPE),
                inputs.get("backlight_base.z", hinge_z + 25, SHAPE),
            )
        top += [(end_x, end_z, True), (*foot, True), (hinge_x, hinge_z, False)]
        tail_z = hinge_z if bp.body_type == "pickup" else hinge_z - 25
        top.append((tail, tail_z, False))
        backlight, cab_end = (foot, (end_x, end_z)), foot[0]
    else:
        tail_z = inputs.assume(
            "tail_top_z", hinge_z - 90 if bp.body_type == "van" else belt + 20, SHAPE
        )
        top += [(hinge_x, hinge_z, True), (tail, tail_z, False)]
        backlight = None if bp.body_type == "van" else ((tail, tail_z), (hinge_x, hinge_z))
        cab_end = tail
        end_x = hinge_x
    centre = through(Knot(x, z, corner) for x, z, corner in top)

    # Seen from above, the body narrows towards both ends.
    narrow = through(
        Knot(x, value)
        for x, value in (
            (nose, inputs.assume("nose_width_share", 0.90, SHAPE, "ratio")),
            (nose - 0.35 * front, inputs.assume("front_width_share", 0.965, SHAPE, "ratio")),
            (min(front_axle, base_x + 1), 1.0),
            (rear_axle, 1.0),
            (tail + 0.35 * rear, inputs.assume("rear_width_share", 0.98, SHAPE, "ratio")),
            (tail, inputs.assume("tail_width_share", 0.93, SHAPE, "ratio")),
        )
    )
    inputs.assume("side_line_heights", "shoulder 70 below belt; crease at 32%", SHAPE, "text")
    deck = hinge_z if bp.body_type in ("three_box", "pickup") else belt

    def side(x):
        return half * narrow(x)

    def foot_line_z(x):
        return low_z(x)

    front_z = hood_z - 45 - 40
    low_z = through(
        [
            Knot(nose, front_z),
            Knot(base_x, min(foot_z, base_z)),
            Knot(head_x, belt),
            Knot(max(peak_x - 200, cab_end + 200), belt),
            Knot(hinge_x, min(deck, hinge_z) - 15 if deck == hinge_z else belt),
            Knot(tail, (tail_z if deck == hinge_z else belt) - 25),
        ]
    )
    ratio = foot_y / half
    glass = Line(lambda x: side(x) * ratio, foot_line_z, True, False)
    rail_foot = ratio * half - inputs.assume("pillar_foot_step", 55.0, SHAPE)
    hood_y = inputs.get("hood_width", 1.4 * half, SHAPE) / 2
    crease_share = inputs.assume("hood_line_share", 0.86, SHAPE, "ratio")
    hood = inputs.fit(
        "hood_width",
        min(2 * hood_y, 2 * 0.97 * side(base_x)),
        "The hood must be narrower than the body",
        "blueprint_contradiction",
    )
    inputs.assume(
        "hood_crease", "from the nose to the foot of the windshield pillar", SHAPE, "text"
    )
    inputs.assume("roof_line_shares", "nose 0.9, roof end 0.96, tail 0.93 to 0.95", SHAPE, "text")
    inputs.assume(
        "roof_rail_below_centre",
        "14 mm at the nose, 4 mm at the windshield, 6 to 12 mm at the tail",
        SHAPE,
        "text",
    )
    swell = ", ".join(f"{name} {share:g}" for name, share in SWELL.items())
    inputs.assume("section_swell", f"{swell}; roof 0.45", "Share of the strip's width", "text")
    rail = [
        (nose, hood_y * crease_share * 0.9, False),
        (base_x, rail_foot, True),
        (head_x, roof_y, True),
        (peak_x, roof_y, False),
        (end_x, roof_y * 0.96, True),
    ]
    if bp.body_type in ("three_box", "pickup"):
        rail += [(cab_end, rail_foot, True), (tail, rail_foot * 0.93, False)]
    else:
        rail += [(tail, rail_foot * 0.95, False)]
    rail_y = through(Knot(x, y, corner) for x, y, corner in rail)
    # Distance of the rail below the centre line: small over the hood and deck, larger at the roof.
    below = [
        (nose, 14.0, False),
        (base_x, 4.0, True),
        (head_x, crown, True),
        (peak_x, drop, False),
        (end_x, drop, True),
    ]
    if bp.body_type in ("three_box", "pickup"):
        below += [(cab_end, 6.0, True), (tail, 6.0, False)]
    else:
        below += [(tail, 12.0, False)]
    below = through(Knot(x, z, corner) for x, z, corner in below)

    rocker_y = inputs.assume("rocker_width_share", 0.93, SHAPE, "ratio")
    crease_y = inputs.assume("lower_crease_width_share", 0.985, SHAPE, "ratio")
    lift = through(
        [
            Knot(nose, inputs.assume("nose_underside_lift", 60.0, SHAPE)),
            Knot(nose - 0.6 * front, 0.0),
            Knot(rear_axle - 0.3 * rear, 0.0),
            Knot(tail, inputs.assume("tail_underside_lift", 90.0, SHAPE)),
        ]
    )

    def shoulder_z(x):
        return low_z(x) - 70

    def under(x):
        return clearance + lift(x)

    lines = {
        "rocker": Line(lambda x: side(x) * rocker_y, under, True, False),
        "lower_crease": Line(
            lambda x: side(x) * crease_y,
            lambda x: under(x) + 0.32 * (shoulder_z(x) - under(x)),
            True,
            False,
        ),
        "shoulder": Line(side, shoulder_z, True, False),
        "glass_base": glass,
        "roof_rail": Line(rail_y, lambda x: centre(x) - below(x), True, False),
        "centre": Line(lambda x: 0.0, centre, False, False),
    }
    assert tuple(lines) == FEATURE_LINES
    for name, line in bp.feature_lines.items():
        lines[name] = _traced(line)
    breaks = [nose + OVERRUN, *(x for x, _, corner in top if corner), tail - OVERRUN]
    # Split a long loft where the lines run level, so that the joint does not show.
    for level in (peak_x, rear_axle):
        i = next((i for i, x in enumerate(breaks) if x < level), 0)
        if i and breaks[i - 1] - breaks[i] > LONGEST:
            if min(breaks[i - 1] - level, level - breaks[i]) > SPACING:
                breaks.insert(i, level)
    spans = [spread(a, b, SPACING, 5, 9) for a, b in zip(breaks, breaks[1:], strict=False)]
    body = BodyShape(
        lines=lines,
        nose=nose,
        tail=tail,
        spans=spans,
        windshield=((base_x, base_z), (head_x, head_z + crown)),
        backlight=backlight,
        cab_end=cab_end,
        roof_end=(hinge_x, hinge_z) if cab_end == tail else None,
    )
    if bp.traced("silhouette", "side"):
        from ves.generators import outlines

        body = outlines.reshape(inputs, body)
        base_x, nose = body.windshield[0][0], body.nose
        narrow = through(
            [Knot(x, body.traced.plan(x) / half) for x in spread(tail, nose, 100, 9, 60)]
        )
    # The hood's own edge. It is not the crease that runs to the foot of the windshield pillar.
    edge = [(x, hood / 2 * narrow(x)) for x in spread(nose - 90, base_x + 5, 100, 5, 40)]
    body.panels["hood_edge"] = [(x, y, _hood_z(body, x, y)) for x, y in edge]
    return body


def _hood_z(body: BodyShape, x: float, y: float) -> float:
    if body.traced is not None and y <= body.traced.width(x, z := body.traced.upper(x, y)):
        return z
    return skin_z(body, x, y)


def skin_y(body: BodyShape, x: float, z: float) -> float:
    """Half width of the side of the body at one height, between the rocker and the roof rail."""
    points = left_points(body, x)
    side = [p for p in points if p[1] <= body.at("roof_rail", x)[1]]
    return interpolate([p[1] for p in side], [p[0] for p in side], z)


def skin_z(body: BodyShape, x: float, y: float) -> float:
    """Height of the upper surface at one distance from the centre plane."""
    curve = section_curve(body, x)[::-1]
    for (y0, z0), (y1, z1) in zip(curve, curve[1:], strict=False):
        if y0 <= y <= y1:
            return z0 + (z1 - z0) * (y - y0) / (y1 - y0) if y1 > y0 else z0
    raise ValueError(f"The body is narrower than {y:.0f} mm at x = {x:.0f}")


def left_points(body: BodyShape, x: float) -> list[tuple[float, float]]:
    """(y, z) from the rocker up to the centre: each line, and one point between neighbours."""
    if body.traced is not None:
        return body.traced.left_points(x)
    lines = [body.at(name, x) for name in FEATURE_LINES]
    points = [lines[0]]
    for region, a, b in zip(SWELL, lines, lines[1:], strict=False):
        dy, dz = b[0] - a[0], b[1] - a[1]
        share = SWELL[region]
        points += [((a[0] + b[0]) / 2 + dz * share, (a[1] + b[1]) / 2 - dy * share), b]
    rail, centre = lines[-2], lines[-1]
    points.append((0.55 * rail[0], centre[1] - 0.55**2 * (centre[1] - rail[1])))
    return [*points, centre]


def region_points(body: BodyShape, x: float) -> dict[str, tuple[float, float]]:
    """The middle point of each region at one station, named after the region."""
    return dict(zip(list(REGIONS)[1:], left_points(body, x)[1::2], strict=True))


def section_curve(body: BodyShape, x: float) -> list[tuple[float, float]]:
    """Close-set points along the left half of the section, bottom to top."""
    points, sharp = left_points(body, x), [0]
    sharp += [2 * i for i, n in enumerate(FEATURE_LINES) if 0 < i and body.lines[n].crease]
    if sharp[-1] != len(points) - 1:
        sharp.append(len(points) - 1)
    curve = [points[0]]
    for a, b in zip(sharp, sharp[1:], strict=False):
        curve += chords(points[a : b + 1])[1:]
    return curve


def signed_distance(body: BodyShape, point) -> float:
    """Distance from the section at the point's station, positive outside the body."""
    x, y, z = point[0], abs(point[1]), point[2]
    curve, best, side = section_curve(body, x), math.inf, 1.0
    for (ay, az), (by, bz) in zip(curve, curve[1:], strict=False):
        dy, dz = by - ay, bz - az
        t = min(max(((y - ay) * dy + (z - az) * dz) / (dy * dy + dz * dz), 0), 1)
        ey, ez = y - ay - t * dy, z - az - t * dz
        away = math.hypot(ey, ez)
        if away < best:
            best, side = away, 1.0 if ey * dz - ez * dy >= 0 else -1.0
    return best * side
