"""Ladder frame and unibody floor structure, each one solid."""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from ves.generators import steps
from ves.generators.body import (
    DESIGN,
    MOUNT_RISE,
    SHAPE,
    WALL,
    BodyShape,
    rail_top,
    shape,
    wheels,
)
from ves.generators.curves import interpolate, running_median, spread
from ves.generators.inputs import Inputs, MissingInput
from ves.generators.ladder import members, rail_points, rail_size

BITE = 2.5  # Joined parts reach this far into each other, half a tube wall.
TUNNEL_SHARE = 0.24  # Half the tunnel, of the floor from the centre plane to the wheel housing.
RAIL_TOLERANCE = 0.5  # Largest distance in y or z between a built rail and its smoothed line.


Point = tuple[float, float, float]


@dataclass(frozen=True)
class FrameShape:
    """Where the finished frame must have a surface, so that a wrong frame is noticed."""

    front: float
    rear: float
    # Walls are at least 5 mm thick, so a tube that was not hollowed out misses its inner marks by
    # more than the tolerance.
    marks: dict[str, Point]  # Left side and centre; the mirror check covers the right side.
    # Where an assumption shows: lowest x, y, z and then the highest.
    boxes: dict[str, list[float]] = field(default_factory=dict)


def recipe_steps(inputs: Inputs) -> tuple[FrameShape, list[dict]]:
    kind = inputs.blueprint.construction
    if kind is None:
        raise MissingInput("frame", ["construction"])
    return _ladder(inputs) if kind == "ladder" else _unibody(inputs)


def _ladder(inputs: Inputs) -> tuple[FrameShape, list[dict]]:
    points = rail_points(inputs)
    width, height = rail_size(inputs)
    wall = inputs.assume("rail_wall", 5.0, DESIGN)
    xs = [p[0] for p in points]
    # Brackets hide the rail edge in places and make a traced line jump sideways. Resample evenly,
    # drop the jumps, then keep the ends where they are.
    even = spread(xs[0], xs[-1], 40, 2, 400)
    reach = int(inputs.assume("rail_smoothing", 400.0, "Removes jumps caused by brackets") / 40)
    ys = running_median([interpolate(xs, [p[1] for p in points], x) for x in even], reach)
    zs = running_median([interpolate(xs, [p[2] for p in points], x) for x in even], 1)
    ys = _soften(ys, 3)
    zs = _soften(zs, 1)

    def along(values, x):
        """Runs straight on past both ends, where the bore leaves the rail."""
        inside = min(max(x, even[0]), even[-1])
        i = 1 if x < even[0] else len(even) - 1
        slope = (values[i] - values[i - 1]) / (even[i] - even[i - 1])
        return interpolate(even, values, inside) + slope * (x - inside)

    def rail_y(x):
        return along(ys, x)

    def rail_z(x):
        return along(zs, x)

    front, rear = xs[-1], xs[0]
    for name, line, axis in (("sideways", rail_y, 1), ("in_height", rail_z, 2)):
        off = max(abs(line(p[0]) - p[axis]) for p in points)
        inputs.assume(f"rail_moved_{name}_by", round(off, 1), "Largest effect of the smoothing")
    marks = {}
    # Straight faces with a section at each bend. A smooth loft strays from a line that bends
    # sharply, and so do sections at even distances.
    bends = _bends(list(zip(even, ys, zs, strict=True)), RAIL_TOLERANCE)[::-1]
    pieces = [bends[i : i + 31] for i in range(0, len(bends) - 1, 30)]
    made, hollows, joined = [], [], []
    for side, label in ((1, "left"), (-1, "right")):
        for part, less, extra in (("rail", 0.0, 0.0), ("bore", wall, 5.0)):
            for i, piece in enumerate(pieces, 1):
                # The bore runs out through both open ends of the rail.
                stations = list(piece)
                stations[0] += extra if i == 1 else 0
                stations[-1] -= extra if i == len(pieces) else 0
                name = f"{part}-{label}-{i}"
                sections = []
                for x in stations:
                    profile = {
                        "kind": "rectangle",
                        "width": width - 2 * less,
                        "height": height - 2 * less,
                        "center": [round(side * rail_y(x), 4), round(rail_z(x), 4)],
                    }
                    sections.append(steps.section(profile, x))
                made.append({"op": "loft", "id": name, "sections": sections, "ruled": True})
                (hollows if part == "bore" else joined).append(name)
    cross = members(inputs, "crossmember", points)
    inputs.assume(
        "crossmember_section", "open channel, 5 mm wall, 60% of rail height", DESIGN, "text"
    )
    for i, member in enumerate(cross, 1):
        if member.width is None or not rear < member.x < front:
            inputs.skip(f"crossmember-{i}", ["its width, or a station on the rail"])
            continue
        x0, x1 = member.x - member.width / 2, member.x + member.width / 2
        x0, x1 = max(x0, rear + 5), min(x1, front - 5)
        if x1 - x0 < member.width - 0.05:
            inputs.assume(f"crossmember_{i}_width", x1 - x0, "Cut short at the end of the rail")
        marks[f"crossmember-{i} front"] = (x1, 0.0, rail_z(member.x))
        marks[f"crossmember-{i} rear"] = (x0, 0.0, rail_z(member.x))
        z, deep = rail_z(member.x), 0.3 * height
        marks[f"crossmember-{i} hollow"] = ((x0 + x1) / 2, 0.0, z + deep - wall)
        channel = [
            (x0, z - deep),
            (x0 + wall, z - deep),
            (x0 + wall, z + deep - wall),
            (x1 - wall, z + deep - wall),
            (x1 - wall, z - deep),
            (x1, z - deep),
            (x1, z + deep),
            (x0, z + deep),
        ]
        # The rail may bend within the member's width; stop inside the wall at the nearest point.
        half = min(rail_y(x) for x in (x0, member.x, x1)) - width / 2 + BITE
        lean = max(rail_y(x) for x in (x0, member.x, x1)) - width / 2 + BITE - half
        if lean > wall - BITE:
            half += min(lean, width / 2)
        made.append(steps.along_y(f"cross-{i}", channel, -half, half))
        joined.append(f"cross-{i}")
    mounts = members(inputs, "body_mount", points)
    top = rail_top(inputs)
    inputs.assume("mount_pad", "70 mm pad, 15 mm above the rail", DESIGN, "text")
    for i, member in enumerate(mounts, 1):
        if member.y is None or not rear + 45 < member.x < front - 45:
            inputs.skip(f"body-mount-{i}", ["its y, or a station on the rail"])
            continue
        x, y = member.x, member.y
        crest = max(rail_z(x + d) for d in (-35, 0, 35)) + height / 2
        low = min(rail_z(x + d) for d in (-35, 0, 35)) + height / 2
        out = y - rail_y(x) - width / 2
        marks[f"body-mount-{i}"] = (x, y, max(crest, top(x)) + MOUNT_RISE)
        for side, label in ((1, "l"), (-1, "r")):
            names = []
            if out > -35 + 1:  # The pad overhangs the rail, so a bracket carries it.
                inner = min(rail_y(x + d) for d in (-40, 0, 40)) + width / 2 - BITE
                name = f"bracket-{i}{label}"
                z0 = low - 0.45 * height
                made.append(
                    steps.box(
                        name, (x - 40, x + 40), (side * inner, side * (y + 38)), (z0, low - 8)
                    )
                )
                names.append(name)
                foot = low - 8 - BITE
            else:
                foot = low - BITE
            name = f"pad-{i}{label}"
            circle = {
                "kind": "circle",
                "radius": 35.0,
                "center": [round(x, 4), round(side * y, 4)],
            }
            made.append(steps.along_z(name, circle, foot, max(crest, top(x)) + MOUNT_RISE))
            joined += [*names, name]
    made += steps.combine_all("union", "solid-frame", joined[0], joined[1:])
    # Bores are cut last, so brackets and members never fill the tubes.
    made += steps.combine_all("cut", "frame", "solid-frame", hollows)
    for x in spread(front - 40, rear + 40, 300, 3, 40):
        y, z = rail_y(x), rail_z(x)
        marks[f"rail-bottom@{x:.0f}"] = (x, y, z - height / 2)
        marks[f"rail-hollow@{x:.0f}"] = (x, y + width / 2 - wall, z)
        if all(abs(x - m.x) > 45 for m in mounts):
            marks[f"rail-outside@{x:.0f}"] = (x, y + width / 2, z)
        if all(abs(x - m.x) > (m.width or 0) / 2 + 5 for m in cross):
            marks[f"rail-inside@{x:.0f}"] = (x, y - width / 2, z)
    deep, wide = height / 2, max(map(abs, ys)) + width / 2
    boxes = {"rail_path": [rear, -wide, min(zs) - deep, front, wide, max(zs) + deep]}
    return FrameShape(front, rear, marks, boxes), made


def _bends(line: list[Point], tolerance: float) -> list[float]:
    """The x of as few points as describe the line in y and z within the tolerance."""
    (x0, y0, z0), (x1, y1, z1) = line[0], line[-1]

    def off(point):
        share = (point[0] - x0) / (x1 - x0)
        return max(
            abs(point[1] - y0 - (y1 - y0) * share),
            abs(point[2] - z0 - (z1 - z0) * share),
        )

    worst = max(range(len(line)), key=lambda i: off(line[i]))
    if off(line[worst]) <= tolerance:
        return [x0, x1]
    return _bends(line[: worst + 1], tolerance)[:-1] + _bends(line[worst:], tolerance)


def _soften(values: list[float], rounds: int) -> list[float]:
    for _ in range(rounds):
        values = [
            values[0],
            *((a + 2 * b + c) / 4 for a, b, c in zip(values, values[1:], values[2:], strict=False)),
            values[-1],
        ]
    return values


def _unibody(inputs: Inputs) -> tuple[FrameShape, list[dict]]:
    body: BodyShape = shape(inputs)
    front_axle, rear_axle = inputs.axles("unibody-floor")
    (clearance,) = inputs.require("unibody-floor", "ground_clearance")
    rolling = wheels(inputs)
    gap = inputs.assume("body_gap", 12.0, DESIGN)
    wall = WALL
    sheet = inputs.assume(
        "sheet_thickness", 6.0, "Thicker than real sheet, so that it can be built"
    )
    floor = inputs.get("floor_height", clearance + 130, SHAPE)
    bulkhead = inputs.get("firewall.x", body.windshield[0][0] + 110, SHAPE)
    reach = max(w.radius for w in rolling) + 40 + 20 + gap  # Housing radius plus the gap.
    inside = min(abs(w.centre_y) - w.width / 2 for w in rolling) - 40 - 20 - gap
    kick = inputs.get("floor_kick_up.x", rear_axle + reach + 60, SHAPE)
    kick = inputs.fit(
        "floor_kick_up.x",
        min(max(kick, rear_axle + 80), bulkhead - 600),
        "The floor runs level for at least 600 mm and rises at least 80 mm ahead of the rear axle",
        "generator_limit",
    )
    kick_end = inputs.get("floor_kick_end.x", kick - 220, SHAPE)
    kick_end = inputs.fit(
        "floor_kick_end.x",
        min(kick_end, kick - 80),
        "The rise needs at least 80 mm",
        "generator_limit",
    )
    raised = inputs.assume("rear_floor_height", max(rolling[2].radius + 130, floor + 80), SHAPE)
    stern = body.tail + 260
    prow = body.nose - 260
    inputs.assume("structure_end_setback", 260.0, SHAPE)
    front_z = inputs.assume("front_rail_height", max(rolling[0].radius + 60, floor + 90), SHAPE)
    if body.traced is not None:
        # Where the underside rises towards a bumper, the rails end ahead of its lip.
        rear_lip, _ = body.traced.ends_at(inside, raised + BITE - 100)
        _, front_lip = body.traced.ends_at(inside, front_z - 50)
        # A bumper that slants in below also leaves less room, most of all at the outer corner.
        behind = body.traced.rear_room(inside, raised + BITE - 100, raised + BITE)
        ahead = body.traced.front_room(inside, front_z - 50, front_z + 50)
        ends = (
            max(stern, rear_lip + gap + 20, behind + gap),
            min(prow, front_lip - gap - 20, ahead - gap),
        )
        if ends != (stern, prow):
            stern, prow = ends
            inputs.assume(
                "structure_ends", f"x = {stern:.0f} and {prow:.0f}", "Ahead of the bumpers", "text"
            )

    # Floor pan: narrow between the wheels, wide between the sills.
    low = [(bulkhead, floor), (kick, floor), (kick_end, raised), (stern, raised)]
    pan = low + [(x, z + sheet) for x, z in reversed(low)]
    made = [steps.along_y("pan", pan, -inside, inside)]
    joined = ["pan"]

    # Sills run between the wheel housings, inside the body side.
    x0, x1 = front_axle - reach, rear_axle + reach
    limit = min(body.at("rocker", x)[0] for x in (x0, (x0 + x1) / 2, x1)) - 1.6 * wall - gap
    wide = inputs.get("sill_half_width", limit, SHAPE)
    wide = inputs.fit(
        "sill_half_width",
        min(wide, limit),
        "The sill must fit in the body",
        "blueprint_contradiction",
    )
    bottom = inputs.get("sill_bottom_height", clearance + 20, SHAPE)
    crest = inputs.get("sill_top_height", floor + 70, SHAPE)
    if bottom < clearance or crest < floor + 3 * sheet or crest - bottom < 60:
        why = "The sill heights do not fit the floor and the ground clearance"
        bottom = inputs.fit("sill_bottom_height", clearance, why, "blueprint_contradiction")
        crest = inputs.fit(
            "sill_top_height", max(floor + 70, clearance + 90), why, "blueprint_contradiction"
        )
    sill_width = inputs.assume("sill_width", 90.0, SHAPE)
    pan_low, pan_high = floor, floor + sheet
    for side, label in ((1, "left"), (-1, "right")):
        a, b = side * (wide - sill_width), side * wide
        made.append(steps.box(f"sill-{label}", (x0, x1), (a, b), (bottom, crest)))
        a, b = side * (wide - sill_width + sheet), side * (wide - sheet)
        made.append(
            steps.box(
                f"sill-bore-{label}", (x0 + 5, x1 - 5), (a, b), (bottom + sheet, crest - sheet)
            )
        )
        joined.append(f"sill-{label}")
        edge = side * (wide - sill_width + sheet / 2)
        ends = min(x0, bulkhead), max(x1, kick)
        made.append(
            steps.box(f"side-pan-{label}", ends, (side * (inside - 20), edge), (pan_low, pan_high))
        )
        joined.append(f"side-pan-{label}")

    # Bulkhead: follows the hood and the fenders from below at an even distance.
    base, less = floor - 10, wall + gap
    glass, shoulder = body.at("glass_base", bulkhead), body.at("shoulder", bulkhead)
    side = [(wide, base), (wide, shoulder[1] - less)]
    if (away := abs(bulkhead - front_axle)) < reach:
        # The firewall stands between the front wheels, so it steps in around their housings.
        over = rolling[0].radius + math.sqrt(reach**2 - away**2)
        side = [(inside, base), (inside, min(over, shoulder[1] - less))]
        if over < shoulder[1] - less - 40:
            side += [(wide, over), (wide, shoulder[1] - less)]
    side += [
        (min(glass[0] - 2 * less, side[-1][0] - 5), glass[1] - 1.6 * less),
        (0.0, body.at("centre", bulkhead)[1] - 1.6 * less),
    ]
    plate = side + [(-y, z) for y, z in reversed(side[:-1])]
    made.append(steps.along_x("bulkhead", plate, bulkhead - sheet, bulkhead))
    joined.append("bulkhead")

    # Front and rear rails with a beam across each end.
    rail_w, rail_h = 70.0, 100.0
    inputs.assume("unibody_rail_section", "70 x 100 mm box", DESIGN, "text")
    centre = inside - rail_w / 2 - 5
    bores = ["sill-bore-left", "sill-bore-right"]
    for part, near, far, z in (
        ("front-rail", bulkhead - BITE, prow, front_z),
        ("rear-rail", kick_end + 40, stern, raised - rail_h / 2 + BITE),
    ):
        for side, label in ((1, "left"), (-1, "right")):
            y = side * centre
            made.append(
                steps.box(
                    f"{part}-{label}",
                    (near, far),
                    (y - rail_w / 2, y + rail_w / 2),
                    (z - rail_h / 2, z + rail_h / 2),
                )
            )
            joined.append(f"{part}-{label}")
            inset = sheet if far > near else -sheet
            made.append(
                steps.box(
                    f"{part}-bore-{label}",
                    (near + inset, far + inset),
                    (y - rail_w / 2 + sheet, y + rail_w / 2 - sheet),
                    (z - rail_h / 2 + sheet, z + rail_h / 2 - sheet),
                )
            )
            bores.append(f"{part}-bore-{label}")
        beam = (far - 40, far) if far > near else (far, far + 40)
        inner = centre - rail_w / 2 + BITE
        made.append(
            steps.box(
                f"{part}-beam", beam, (-inner, inner), (z - rail_h / 2 + 10, z + rail_h / 2 - 10)
            )
        )
        joined.append(f"{part}-beam")

    top = body.at("centre", bulkhead)[1] - 1.6 * less
    marks = {
        "firewall front": (bulkhead, 0.0, (floor + 140 + top) / 2),
        "firewall rear": (bulkhead - sheet, 0.0, (floor + 160 + top) / 2),
        "floor rise start": (kick, 0.9 * inside, floor),
        "floor rise end": (kick_end, 0.0, raised + sheet),
        "rear floor": ((kick_end + stern) / 2, 0.0, raised + sheet),
        "front rail": ((bulkhead + prow) / 2, centre, front_z - rail_h / 2),
        "rear rail": ((kick_end + stern) / 2, centre, raised - rail_h + BITE),
        "front beam": (prow, 0.0, front_z),
        "rear beam": (stern, 0.0, raised - rail_h / 2 + BITE),
    }
    for x in spread(x0 - 10, x1 + 10, 300, 3, 20):
        marks[f"sill-outside@{x:.0f}"] = (x, wide, (bottom + crest) / 2)
        marks[f"sill-bottom@{x:.0f}"] = (x, wide - sill_width / 2, bottom)
        marks[f"sill-hollow@{x:.0f}"] = (x, wide - sheet, (bottom + crest) / 2)
    # No place on the floor is farther than 150 mm from a mark in x or in y.
    tunnel = inputs.get(
        "tunnel_half_width", round(TUNNEL_SHARE * inside), "A usual share of the floor's width"
    )
    middle = tunnel + sheet + 15 if tunnel <= inside - 60 else 0.0
    for x in spread(bulkhead - 40, kick + 40, 300, 3, 20):
        for y in spread(middle, 0.98 * inside, 300, 2, 10):
            marks[f"floor@{x:.0f}, {y:.0f}"] = (x, y, floor)
    # The strip between the floor and the sill.
    strip = (inside + wide - sill_width) / 2
    if wide - sill_width > inside + 10:
        for x in spread(min(x0, bulkhead) - 40, max(x1, kick) + 40, 300, 3, 20):
            marks[f"side-floor@{x:.0f}"] = (x, strip, pan_low)
    for x in spread(kick, kick_end, 150, 3, 10)[1:-1]:
        for y in spread(0.0, 0.98 * inside, 300, 2, 10):
            z = floor + (raised - floor) * (x - kick) / (kick_end - kick)
            marks[f"floor-rise@{x:.0f}, {y:.0f}"] = (x, y, z)
    for x in spread(kick_end - 10, stern + 60, 300, 3, 20):
        for y in spread(0.0, 0.98 * inside, 300, 2, 10):
            marks[f"rear-floor@{x:.0f}, {y:.0f}"] = (x, y, raised + sheet)
    for x in spread(kick_end - 10, stern + 10, 200, 3, 20):
        marks[f"rear-floor-edge@{x:.0f}"] = (x, inside, raised + sheet / 2)
    for name, near, far, z in (
        ("front-rail", bulkhead + 20, prow - 10, front_z),
        ("rear-rail", kick_end + 20, stern + 10, raised - rail_h / 2 + BITE),
    ):
        for x in spread(near, far, 200, 3, 20):
            marks[f"{name}-outside@{x:.0f}"] = (x, centre + rail_w / 2, z)
            marks[f"{name}-hollow@{x:.0f}"] = (x, centre + rail_w / 2 - sheet, z)

    boxes = {}
    if tunnel > inside - 60:
        inputs.skip("tunnel", ["a tunnel_half_width that fits between the wheels"])
    else:
        rise = inputs.assume("tunnel_height", 140.0, SHAPE)
        slope = 0.7 * tunnel
        roof = [(tunnel, floor), (slope, floor + rise), (-slope, floor + rise), (-tunnel, floor)]
        hump = [
            (y + sheet * (1 if y > 0 else -1), z + (sheet if z > floor else 0)) for y, z in roof
        ]
        made.append(steps.along_x("tunnel", hump, kick, bulkhead - sheet / 2))
        joined.append("tunnel")
        marks["tunnel"] = ((kick + bulkhead) / 2, 0.0, floor + rise + sheet)
        marks["tunnel hollow"] = ((kick + bulkhead) / 2, 0.0, floor + rise)
        hollow = [(tunnel, floor - 1), *roof[1:3], (-tunnel, floor - 1)]
        made.append(steps.along_x("tunnel-bore", hollow, kick + sheet, bulkhead + 5))
        bores.append("tunnel-bore")
        out = tunnel + sheet
        boxes["tunnel_half_width"] = [kick, -out, floor, bulkhead, out, floor + rise + sheet]
    made += steps.combine_all("union", "solid-floor", joined[0], joined[1:])
    made += steps.combine_all("cut", "frame", "solid-floor", bores)
    return FrameShape(prow, stern, marks, boxes), made
