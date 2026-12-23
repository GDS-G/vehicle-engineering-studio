"""Ladder frame and unibody floor structure, each one solid."""

from __future__ import annotations

import math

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

BITE = 2.5  # Joined parts reach this far into each other, half a tube wall.


def recipe_steps(inputs: Inputs) -> list[dict]:
    kind = inputs.blueprint.construction
    if kind is None:
        raise MissingInput("frame", ["construction"])
    return _ladder(inputs) if kind == "ladder" else _unibody(inputs)


def _ladder(inputs: Inputs) -> list[dict]:
    path = inputs.blueprint.rail_path
    if path is None:
        raise MissingInput("ladder-frame", ["rail_path"])
    width, height = inputs.require("ladder-frame", "rail_width", "rail_height")
    wall = inputs.assume("rail_wall", 5.0, DESIGN)
    points = path.points[::-1]
    xs = [p[0] for p in points]
    # Brackets hide the rail edge in places and make a traced line jump sideways. Resample evenly,
    # drop the jumps, then keep the ends where they are.
    even = spread(xs[0], xs[-1], 40, 2, 400)
    reach = int(inputs.assume("rail_smoothing", 200.0, "Removes jumps caused by brackets") / 40)
    ys = running_median([interpolate(xs, [p[1] for p in points], x) for x in even], reach)
    zs = running_median([interpolate(xs, [p[2] for p in points], x) for x in even], 1)
    ys = _soften(ys, 3)
    zs = _soften(zs, 1)

    def rail_y(x):
        return interpolate(even, ys, x)

    def rail_z(x):
        return interpolate(even, zs, x)

    front, rear = xs[-1], xs[0]
    # A smooth loft through many sections wobbles near its ends, so each rail is made of short ones.
    joints = spread(front, rear, 600, 2, 16)
    pieces = [spread(a, b, 150, 5, 5) for a, b in zip(joints, joints[1:], strict=False)]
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
                made.append({"op": "loft", "id": name, "sections": sections})
                (hollows if part == "bore" else joined).append(name)
    cross = [m for m in inputs.blueprint.members if m.kind == "crossmember"]
    if not cross:
        inputs.skip("crossmembers", ["members"])
    inputs.assume(
        "crossmember_section", "open channel, 5 mm wall, 60% of rail height", DESIGN, "text"
    )
    for i, member in enumerate(cross, 1):
        if member.width is None or not rear < member.x < front:
            inputs.skip(f"crossmember-{i}", ["its width, or a station on the rail"])
            continue
        x0, x1 = member.x - member.width / 2, member.x + member.width / 2
        x0, x1 = max(x0, rear + 5), min(x1, front - 5)
        z, deep = rail_z(member.x), 0.3 * height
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
    mounts = [m for m in inputs.blueprint.members if m.kind == "body_mount"]
    if not mounts:
        inputs.skip("body-mounts", ["members"])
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
    return made


def _soften(values: list[float], rounds: int) -> list[float]:
    for _ in range(rounds):
        values = [
            values[0],
            *((a + 2 * b + c) / 4 for a, b, c in zip(values, values[1:], values[2:], strict=False)),
            values[-1],
        ]
    return values


def _unibody(inputs: Inputs) -> list[dict]:
    body: BodyShape = shape(inputs)
    wheelbase, clearance = inputs.require("unibody-floor", "wheelbase", "ground_clearance")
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
    kick = inputs.get("floor_kick_up.x", -wheelbase + reach + 60, SHAPE)
    kick = min(max(kick, -wheelbase + 80), bulkhead - 600)
    kick_end = inputs.get("floor_kick_end.x", kick - 220, SHAPE)
    kick_end = min(kick_end, kick - 80)
    raised = inputs.assume("rear_floor_height", max(rolling[2].radius + 130, floor + 80), SHAPE)
    stern = body.tail + 260
    prow = body.nose - 260
    inputs.assume("structure_end_setback", 260.0, SHAPE)

    # Floor pan: narrow between the wheels, wide between the sills.
    low = [(bulkhead, floor), (kick, floor), (kick_end, raised), (stern, raised)]
    pan = low + [(x, z + sheet) for x, z in reversed(low)]
    made = [steps.along_y("pan", pan, -inside, inside)]
    joined = ["pan"]

    # Sills run between the wheel housings, inside the body side.
    x0, x1 = -reach, -wheelbase + reach
    limit = min(body.at("rocker", x)[0] for x in (x0, (x0 + x1) / 2, x1)) - 1.6 * wall - gap
    wide = inputs.get("sill_half_width", limit, SHAPE)
    if wide > limit:
        inputs.assume("sill_moved_in_by", round(wide - limit, 1), "The sill must fit in the body")
        wide = limit
    bottom = inputs.get("sill_bottom_height", clearance + 20, SHAPE)
    crest = inputs.get("sill_top_height", floor + 70, SHAPE)
    if bottom < clearance or crest < floor + 3 * sheet or crest - bottom < 60:
        inputs.assume(
            "sill_heights_used",
            "ground clearance to 70 mm above the floor",
            "The given sill heights do not fit the floor and the ground clearance",
            "text",
        )
        bottom, crest = clearance, max(floor + 70, clearance + 90)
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
    if abs(bulkhead) < reach:
        # The firewall stands between the front wheels, so it steps in around their housings.
        over = rolling[0].radius + math.sqrt(reach**2 - bulkhead**2)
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
    front_z = inputs.assume("front_rail_height", max(rolling[0].radius + 60, floor + 90), SHAPE)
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

    tunnel = inputs.find("tunnel_half_width")
    if tunnel is None:
        inputs.skip("tunnel", ["tunnel_half_width"])
    elif tunnel > inside - 60:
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
        hollow = [(tunnel, floor - 1), *roof[1:3], (-tunnel, floor - 1)]
        made.append(steps.along_x("tunnel-bore", hollow, kick + sheet, bulkhead + 5))
        bores.append("tunnel-bore")
    made += steps.combine_all("union", "solid-floor", joined[0], joined[1:])
    made += steps.combine_all("cut", "frame", "solid-floor", bores)
    return made
