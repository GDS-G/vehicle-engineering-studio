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
from dataclasses import dataclass, field

from ves.generators import steps
from ves.generators.blueprint import FEATURE_LINES
from ves.generators.curves import Curve, Knot, interpolate, offset_inward, spread, through
from ves.generators.inputs import Inputs, MissingInput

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
WALL = 30.0  # The floor structure must fit inside it, so both generators use this value.
# A loft through few, evenly spaced sections stays closest to the lines; many make it wobble.
SPACING = 300.0
LONGEST = 2400.0  # Nine sections cannot hold the lines of a longer loft closely enough.
OVERRUN = 25.0  # The lofts reach past the ends, so that the rounded end surface cuts them whole.
SHAPE = "No drawing has been traced yet; a plain proportion is used"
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


def shape(inputs: Inputs) -> BodyShape:
    bp = inputs.blueprint
    step = "body"
    wheelbase, front, rear, width, height, clearance = inputs.require(
        step,
        "wheelbase",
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
    nose, tail, half = front, -(wheelbase + rear), width / 2

    peak_x = inputs.get("roof_peak.x", (head_x * 2 + tail) / 3, SHAPE)
    peak_z = inputs.get("roof_peak.z", height, "Taken from the overall height")
    belt = inputs.get("belt_height", clearance + 0.62 * (height - clearance), SHAPE)
    hood_z = inputs.get("hood_front_height", 0.92 * base_z, SHAPE)
    foot_y = inputs.get("a_pillar_base.y", 0.86 * half, SHAPE)
    foot_z = inputs.get("a_pillar_base.z", base_z, "Level with the windshield base")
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
        end_x = min(head_x - length, peak_x - 150)
        end_z = inputs.assume("roof_end_z", peak_z - 45, SHAPE)
        if bp.body_type == "pickup":
            foot = (end_x - inputs.assume("cab_back_slope", 130.0, SHAPE), hinge_z)
        else:
            foot = (
                inputs.assume("backlight_foot_x", end_x + 0.5 * (hinge_x - end_x), SHAPE),
                inputs.assume("backlight_foot_z", hinge_z + 25, SHAPE),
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
            (nose - 0.35 * front, 0.965),
            (min(nose - front, base_x + 1), 1.0),
            (-wheelbase, 1.0),
            (tail + 0.35 * rear, 0.98),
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
    rail_foot = ratio * half - 55
    hood_y = inputs.get("hood_width", 1.4 * half, SHAPE) / 2 * 0.86
    rail = [
        (nose, hood_y * 0.9, False),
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
            Knot(-wheelbase - 0.3 * rear, 0.0),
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
    for level in (peak_x, -wheelbase):
        i = next((i for i, x in enumerate(breaks) if x < level), 0)
        if i and breaks[i - 1] - breaks[i] > LONGEST:
            if min(breaks[i - 1] - level, level - breaks[i]) > SPACING:
                breaks.insert(i, level)
    spans = [spread(a, b, SPACING, 5, 9) for a, b in zip(breaks, breaks[1:], strict=False)]
    return BodyShape(
        lines=lines,
        nose=nose,
        tail=tail,
        spans=spans,
        windshield=((base_x, base_z), (head_x, head_z + crown)),
        backlight=backlight,
        cab_end=cab_end,
        roof_end=(hinge_x, hinge_z) if cab_end == tail else None,
    )


def skin_y(body: BodyShape, x: float, z: float) -> float:
    """Half width of the side of the body at one height, between the rocker and the roof rail."""
    points = left_points(body, x)
    side = [p for p in points if p[1] <= body.at("roof_rail", x)[1]]
    return interpolate([p[1] for p in side], [p[0] for p in side], z)


def left_points(body: BodyShape, x: float) -> list[tuple[float, float]]:
    """(y, z) from the rocker up to the centre: each line, and one point between neighbours."""
    lines = [body.at(name, x) for name in FEATURE_LINES]
    points = [lines[0]]
    for region, a, b in zip(SWELL, lines, lines[1:], strict=False):
        dy, dz = b[0] - a[0], b[1] - a[1]
        share = SWELL[region]
        points += [((a[0] + b[0]) / 2 + dz * share, (a[1] + b[1]) / 2 - dy * share), b]
    rail, centre = lines[-2], lines[-1]
    points.append((0.55 * rail[0], centre[1] - 0.55**2 * (centre[1] - rail[1])))
    return [*points, centre]


def _profile(body: BodyShape, points: list[tuple[float, float]]) -> dict:
    """Closed section. Sketch x is the vehicle's y, sketch y is height."""
    points = [(round(y, 4), round(z, 4)) for y, z in points]
    mirrored = [(-y, z) for y, z in reversed(points[:-1])]
    ring = points + mirrored
    creases = [body.lines[n].crease for n in FEATURE_LINES[:-1]]
    # Index in points of each feature line except the centre is twice its position.
    left = [2 * i for i, sharp in enumerate(creases) if sharp or i == 0]
    last = len(ring) - 1
    marks = left + [last - i for i in reversed(left)]
    segments = [
        {"kind": "spline", "through": ring[a + 1 : b], "to": ring[b]}
        for a, b in zip(marks, marks[1:], strict=False)
    ]
    segments.append({"kind": "line", "to": ring[0]})
    return {"kind": "curve", "start": ring[0], "segments": segments}


def lofts(name: str, spans: list[list[float]], profile_at) -> list[dict]:
    """One smooth loft per span, then one union when there are several."""
    made = [
        {
            "op": "loft",
            "id": f"{name}-{i}",
            "sections": [steps.section(profile_at(x), x) for x in span],
        }
        for i, span in enumerate(spans, 1)
    ]
    ids = [s["id"] for s in made]
    if len(ids) > 1:
        made.append(steps.combine("union", name, ids[0], ids[1:]))
    return made


def inner_ring(body: BodyShape, x: float, depth: float) -> list[tuple[float, float]]:
    """The section at x moved inward so that the wall is `depth` thick square to the surface."""
    ring = _ring(left_points(body, x))
    distances = [depth] * len(ring)
    for reach in (-15.0, 15.0):
        if not body.tail <= x + reach <= body.nose:
            continue
        near = _ring(left_points(body, x + reach))
        moved = offset_inward(ring, [1.0] * len(ring))
        for i, (p, q, n) in enumerate(zip(ring, near, moved, strict=True)):
            slope = ((q[0] - p[0]) * (n[0] - p[0]) + (q[1] - p[1]) * (n[1] - p[1])) / reach
            distances[i] = max(distances[i], depth * min(math.hypot(1, slope), 3.5))
    return offset_inward(ring, distances)


def _ring(points):
    return points + [(-y, z) for y, z in reversed(points[:-1])]


def _inner_profile(body: BodyShape, x: float, depth: float) -> dict:
    left = inner_ring(body, x, depth)[: 2 * len(FEATURE_LINES) - 1]
    # The underside stays open, so the cavity starts below the body.
    left[0] = (left[0][0], body.at("rocker", x)[1] - 40)
    left[1] = ((left[0][0] + left[2][0]) / 2, (left[0][1] + left[2][1]) / 2)
    left[-1] = (0.0, left[-1][1])
    return _profile(body, left)


def _ends(name: str, body: BodyShape, half: float, bow: float, lean: float, inset: float) -> dict:
    """Block that rounds both ends, seen from above and from the side, in one smooth surface.

    Two separate curved cuts would meet in an X-shaped crease on the middle of the nose.
    """
    top = max(body.at("centre", x)[1] for span in body.spans for x in span) + 150
    bends = []
    for x in (body.nose, body.tail):
        low, high = body.at("rocker", x)[1], body.at("centre", x)[1]
        middle, reach = (low + high) / 2, (high - low) / 2 + 60
        bends.append((middle, lean / reach**2))
    if body.roof_end is not None:
        # Keep the rounding ahead of a roof that reaches almost to the tail.
        (x, z), (middle, bend) = body.roof_end, bends[1]
        bends[1] = middle, min(bend, 0.5 * (x - body.tail) / (z - middle) ** 2)
    sections = []
    for i in range(6):
        z = -200 + (top + 200) * i / 5
        nose, tail = (
            x - sign * (inset + bend * (z - middle) ** 2)
            for x, sign, (middle, bend) in zip((body.nose, body.tail), (1, -1), bends, strict=True)
        )
        sections.append(steps.level(_plan(nose, tail, half, bow), z))
    return {"op": "loft", "id": name, "sections": sections, "ruled": False}


def _plan(nose: float, tail: float, half: float, bow: float) -> dict:
    """Outline seen from above: both ends bow forward or rearward by `bow` in the middle."""
    y = half + 60
    corner = bow * (y / half) ** 2
    return {
        "kind": "curve",
        "start": (round(nose - corner, 4), y),
        "segments": [
            {"kind": "line", "to": (round(tail + corner, 4), y)},
            {"kind": "arc", "through": (round(tail, 4), 0), "to": (round(tail + corner, 4), -y)},
            {"kind": "line", "to": (round(nose - corner, 4), -y)},
            {"kind": "arc", "through": (round(nose, 4), 0), "to": (round(nose - corner, 4), y)},
        ],
    }


@dataclass(frozen=True)
class Wheel:
    name: str
    x: float
    side: int
    centre_y: float
    radius: float
    width: float


def wheels(inputs: Inputs) -> list[Wheel]:
    base, diameter, width, front, rear = inputs.require(
        "wheels", "wheelbase", "tyre_diameter", "tyre_width", "front_track", "rear_track"
    )
    return [
        Wheel(f"{end}-{label}", x, side, side * track / 2, diameter / 2, width)
        for end, x, track in (("front", 0.0, front), ("rear", -base, rear))
        for label, side in (("left", 1), ("right", -1))
    ]


def rail_top(inputs: Inputs) -> Curve | None:
    path, height = inputs.blueprint.rail_path, inputs.find("rail_height")
    if path is None or height is None:
        return None
    points = path.points[::-1]
    xs, zs = [p[0] for p in points], [p[2] + height / 2 for p in points]
    return lambda x: interpolate(xs, zs, x)


MOUNT_RISE = 15.0  # Body mounts stand this far above the rail.
FRAME_GAP = 10.0  # Space left between frame and body; rubber mounts are separate parts.


def _floor(inputs: Inputs, body: BodyShape, thickness: float) -> Curve:
    """Underside of the cabin floor of a body that sits on a ladder frame."""
    clearance = inputs.find("ground_clearance")
    wanted = inputs.get("floor_height", clearance + 220, SHAPE) - thickness
    rail = rail_top(inputs)
    if rail is None:
        return lambda x: wanted
    need = MOUNT_RISE + FRAME_GAP
    xs = spread(body.nose, body.tail, 100, 2, 200)[::-1]
    raw = [max(wanted, rail(x) + need) for x in xs]
    # The highest neighbour, so that straight lines between stations stay above the rail.
    held = [max(raw[max(i - 1, 0) : i + 2]) for i in range(len(xs))]
    if max(held) > wanted:
        inputs.assume(
            "floor_raised_by",
            round(max(held) - wanted, 1),
            "The given floor height lies below the top of the frame, so the floor is raised",
        )
    return lambda x: interpolate(xs, held, x)


def _partition(inputs: Inputs, body: BodyShape, half: float) -> tuple[list[dict], float | None]:
    """Floor and firewall in one plate. In a pickup it also fills the bed sides."""
    thickness = inputs.assume("floor_thickness", 25.0, DESIGN)
    under = _floor(inputs, body, thickness)
    wall = inputs.get("firewall.x", body.windshield[0][0] + 110, SHAPE)
    pickup = inputs.blueprint.body_type == "pickup"
    end = body.tail - 50
    xs = spread(wall, body.tail, 200, 3, 60) + [end]
    low = [(x, under(x)) for x in xs]
    high = body.at("centre", wall)[1] + 200
    bed = None
    if pickup:
        cab = body.cab_end + 40
        deck = max(body.at("centre", x)[1] for x in (body.cab_end - 100, body.tail)) + 100
        bed = max(under(x) for x in xs if x <= cab) + thickness
        upper = [(end, deck), (cab, deck)]
        upper += [(cab, under(cab) + thickness)]
        upper += [(x, under(x) + thickness) for x in reversed(xs) if cab < x < wall - thickness]
    else:
        upper = [(x, under(x) + thickness) for x in reversed(xs) if x < wall - thickness]
    behind = wall - thickness
    upper += [(behind, under(behind) + thickness), (behind, high), (wall, high)]
    return [steps.along_y("partition", low + upper, -half - 50, half + 50)], bed


def _windows(inputs: Inputs, body: BodyShape, half: float) -> list[dict]:
    """Openings that meet no other part of the body than the skin they pass through."""
    made = []
    pillar = inputs.assume("pillar_width", 75.0, SHAPE)
    edge = inputs.assume("glass_edge_margin", 60.0, SHAPE)
    for name, plate in (("windshield", body.windshield), ("backlight", body.backlight)):
        if plate is None:
            inputs.skip(f"{name}-opening", ["this body type has none"])
            continue
        (x0, z0), (x1, z1) = plate
        size = math.hypot(x1 - x0, z1 - z0)
        if size < 4 * edge:
            inputs.skip(f"{name}-opening", ["room for a window"])
            continue
        outline = []
        # The bowed tail takes some height off a rear window that ends at the tail.
        low = 3 * edge if x0 == body.tail else edge
        for at in (low, size - edge):
            x = x0 + (x1 - x0) * at / size
            y = body.at("roof_rail", x)[0] - pillar
            outline.append((y, at))
        (y0, a), (y1, b) = outline
        outline = [(-y0, a), (y0, a), (y1, b), (-y1, b)]
        made.append(steps.through_plate(f"{name}-opening", *plate, outline, 100))
        t = (a + b) / 2 / size
        body.openings[f"{name}-opening"] = (x0 + (x1 - x0) * t, 0.0, z0 + (z1 - z0) * t)

    foot, head = body.windshield
    belt = body.at("glass_base", head[0])[1] + 30

    def lean(line, z):
        (x0, z0), (x1, z1) = line
        return x0 + (x1 - x0) * (z - z0) / (z1 - z0)

    def upper(x):
        return body.at("roof_rail", x)[1] - 50

    first, second = inputs.find("front_door_rear.x"), inputs.find("rear_door_rear.x")
    if first is None:
        inputs.skip("side-openings", ["front_door_rear.x"])
        return made
    rear_line = body.backlight or ((body.tail, 0), (body.tail, 1))

    def behind(z):
        return lean(rear_line, z) + pillar + 40

    post = pillar / 2
    edges = [(None, first + post)]
    if inputs.blueprint.body_type != "van":
        if second is not None:
            edges += [(first - post, second + post), (second - post, None)]
        else:
            edges += [(first - post, None)]
    for i, (front, rear) in enumerate(edges, 1):
        top = upper(head[0] - 100 if front is None else front - 40)
        f0, f1 = (
            (lean(body.windshield, z) - pillar for z in (belt, top))
            if front is None
            else (front, front)
        )
        r0, r1 = (max(rear if rear is not None else -math.inf, behind(z)) for z in (belt, top))
        if min(f0 - r0, f1 - r1) < 150 or top - belt < 100:
            inputs.skip(f"side-opening-{i}", ["room for a window"])
            continue
        middle = [(f1 + (r1 - f1) * t) for t in (1 / 3, 2 / 3)]
        crest = [(x, min(upper(x), top + 60)) for x in middle]
        r_top = min(upper(r1), top)
        points = [(f0, belt), (f1, top), *crest, (r1, r_top), (r0, belt)]
        made.append(steps.along_y(f"side-opening-{i}", points, -half - 80, half + 80))
        x, z = (f0 + f1 + r0 + r1) / 4, (belt + min(top, r_top)) / 2
        body.openings[f"side-opening-{i}"] = (x, skin_y(body, x, z), z)
    return made


def _joined(name: str, tools: list[str], made: list[dict]) -> list[str]:
    """One tool instead of many, because the kernel repeats a cut for each tool to check it."""
    if len(tools) > 1:
        made.append(steps.combine("union", name, tools[0], tools[1:]))
        return [name]
    return tools


def recipe_steps(inputs: Inputs) -> tuple[BodyShape, list[dict]]:
    body = shape(inputs)
    half, height = inputs.find("body_width") / 2, inputs.find("height")
    wall = inputs.assume("wall_thickness", WALL, DESIGN)
    bow = inputs.assume("end_bow", 110.0, SHAPE)
    made = lofts("skin", body.spans, lambda x: _profile(body, left_points(body, x)))
    lean = inputs.assume("end_lean", 60.0, SHAPE)
    made.append(_ends("ends", body, half, bow, lean, 0))
    made.append(steps.combine("intersect", "outer", "skin", ["ends"]))

    # Cavity: the same lines moved inward, less the floor plate and the wheel housings.
    ends = body.nose - wall + OVERRUN, body.tail + wall - OVERRUN
    breaks = [span[0] for span in body.spans[1:]]
    breaks = [ends[0], *(x for x in breaks if ends[1] + 40 < x < ends[0] - 40), ends[1]]
    spans = [spread(a, b, SPACING, 5, 9) for a, b in zip(breaks, breaks[1:], strict=False)]
    made += lofts("hollow", spans, lambda x: _inner_profile(body, x, wall))
    made.append(_ends("inner-ends", body, half, bow, lean, wall))
    made.append(steps.combine("intersect", "room", "hollow", ["inner-ends"]))
    kept, arches, bed = [], [], None
    if inputs.blueprint.construction == "ladder":
        plate, bed = _partition(inputs, body, half)
        made += plate
        kept.append("partition")
    try:
        found = wheels(inputs)
    except MissingInput as error:
        inputs.skip("wheel-arches", error.missing)
        found = []
    if found:
        room = inputs.assume("wheel_arch_clearance", 40.0, DESIGN)
        lining = inputs.assume("wheel_housing_thickness", 20.0, DESIGN)
        for w in found:
            radius, inner = w.radius + room, abs(w.centre_y) - w.width / 2 - room
            far = w.side * (half + 100)
            name = f"housing-{w.name}"
            made.append(
                steps.axle_cylinder(
                    name, w.x, w.radius, radius + lining, w.side * (inner - lining), far
                )
            )
            kept.append(name)
            arches.append(
                steps.axle_cylinder(f"arch-{w.name}", w.x, w.radius, radius, w.side * inner, far)
            )
    if kept:
        made.append(steps.combine("cut", "cavity", "room", _joined("kept", kept, made)))
    cutters = arches + _windows(inputs, body, half)
    if bed is not None:
        across = inputs.assume("bed_half_width", 0.74 * half, SHAPE)
        cutters.append(
            steps.box(
                "bed",
                (body.cab_end - 60, body.tail + bow + lean + 40),
                (-across, across),
                (bed, height + 100),
            )
        )
    made += cutters
    inside = "cavity" if kept else "room"
    if cutters:
        joined = _joined("openings", [c["id"] for c in cutters], made)
        made.append(steps.combine("cut", "opened", "outer", joined))
    made.append(steps.combine("cut", "body", "opened" if cutters else "outer", [inside]))
    return body, made
