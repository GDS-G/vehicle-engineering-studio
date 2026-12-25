"""Recipe of the closed master body: skin, cavity, wheel arches and openings.

The shape itself, its lines and its regions are defined in body_shape.py.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from ves.generators import accents, outlines, panels, steps
from ves.generators.blueprint import FEATURE_LINES
from ves.generators.body_shape import (
    ARCH_MM,
    DESIGN,
    OVERRUN,
    SHAPE,
    SPACING,
    WALL,
    BodyShape,
    left_points,
    shape,
    skin_y,
)
from ves.generators.curves import Curve, interpolate, offset_inward, spread
from ves.generators.inputs import Inputs, MissingInput
from ves.generators.ladder import rail_points, rail_size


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
    ahead, behind = inputs.axles("wheels")
    diameter, width, front, rear = inputs.require(
        "wheels", "tyre_diameter", "tyre_width", "front_track", "rear_track"
    )
    return [
        Wheel(f"{end}-{label}", x, side, side * track / 2, diameter / 2, width)
        for end, x, track in (("front", ahead, front), ("rear", behind, rear))
        for label, side in (("left", 1), ("right", -1))
    ]


def rail_top(inputs: Inputs) -> Curve | None:
    if inputs.blueprint.construction != "ladder" and inputs.blueprint.rail_path is None:
        return None
    try:
        points = rail_points(inputs)
    except MissingInput:
        return None  # The frame says what it needs.
    _, height = rail_size(inputs)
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
        why = "The floor must clear the top of the frame"
        wall = inputs.find("firewall.x") or body.windshield[0][0] + 110
        rear = inputs.find("front_door_rear.x") or wall - 1200
        if rear > wall - 200:
            # Without this the front cabin has no length, so no height either.
            rear = inputs.fit(
                "front_door_rear.x",
                wall - 1200,
                f"The front door must end behind the firewall, which is at x = {wall:.0f}",
                "blueprint_contradiction",
            )
        cabin = [z for x, z in zip(xs, held, strict=True) if rear <= x <= wall]
        inputs.fit(
            "floor_height",
            max(cabin) + thickness,
            f"{why}; this is its front cabin height",
            "blueprint_contradiction",
        )
        inputs.assume("floor_highest", round(max(held) + thickness, 1), why)
    return lambda x: interpolate(xs, held, x)


def _partition(inputs: Inputs, body: BodyShape, half: float) -> tuple[list[dict], float | None]:
    """Floor and firewall in one plate. In a pickup it also fills the bed sides."""
    thickness = inputs.assume("floor_thickness", 25.0, DESIGN)
    under = _floor(inputs, body, thickness)
    body.floors.append(lambda x: under(x) + thickness)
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


NO_SIDE_WINDOW = "a window drawn in the side view"


def _windows(inputs: Inputs, body: BodyShape, half: float) -> tuple[list[dict], set[str]]:
    """Openings, and the names of those that may only cut the skin and nothing behind it."""
    made, done, alone = [], set(), set()
    if body.traced is not None:
        made, done, alone = outlines.cut_openings(inputs, body)
    pillar = inputs.assume("pillar_width", 75.0, SHAPE)
    edge = inputs.assume("glass_edge_margin", 60.0, SHAPE)
    for name, plate in (("windshield", body.windshield), ("backlight", body.backlight)):
        if {"windshield": "front", "backlight": "rear"}[name] in done:
            continue
        if plate is None:
            inputs.skip(f"{name}-opening", ["this body type has none"], needed=False)
            continue
        (x0, z0), (x1, z1) = plate
        size = math.hypot(x1 - x0, z1 - z0)
        if size < 4 * edge:
            inputs.skip(f"{name}-opening", ["room for a window"], needed=False)
            continue
        view = "front" if name == "windshield" else "rear"
        inputs.assume(
            f"{'rear_window' if view == 'rear' else name}_added",
            "one opening",
            f"No drawing shows this window. It is cut where the side view has its slope; draw it "
            f"in the {view} view as an opening to give it its own shape",
            unit="text",
        )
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
        ring = [(y, z0 + (z1 - z0) * up / size) for y, up in outline]
        ends = min(x0, x1) - 100, max(x0, x1) + 100
        body.cuts.append(outlines.Cut("front", ring, *ends, f"{name}-opening", glass=True))
        t = (a + b) / 2 / size
        body.openings[f"{name}-opening"] = (x0 + (x1 - x0) * t, 0.0, z0 + (z1 - z0) * t)

    if "side" in done:
        return made, alone
    foot, head = body.windshield
    belt = body.at("glass_base", head[0])[1] + 30

    def lean(line, z):
        (x0, z0), (x1, z1) = line
        return x0 + (x1 - x0) * (z - z0) / (z1 - z0)

    def upper(x):
        return body.at("roof_rail", x)[1] - 50

    first, second = inputs.find("front_door_rear.x"), inputs.find("rear_door_rear.x")
    if first is None:
        inputs.skip("side-openings", [NO_SIDE_WINDOW])
        return made, alone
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
            inputs.skip(f"side-opening-{i}", ["room for a window"], needed=False)
            continue
        middle = [(f1 + (r1 - f1) * t) for t in (1 / 3, 2 / 3)]
        crest = [(x, min(upper(x), top + 60)) for x in middle]
        r_top = min(upper(r1), top)
        points = [(f0, belt), (f1, top), *crest, (r1, r_top), (r0, belt)]
        made.append(steps.along_y(f"side-opening-{i}", points, -half - 80, half + 80))
        body.cuts.append(outlines.Cut("side", points, body.tail, body.nose, f"side-opening-{i}"))
        x, z = (f0 + f1 + r0 + r1) / 4, (belt + min(top, r_top)) / 2
        body.openings[f"side-opening-{i}"] = (x, skin_y(body, x, z), z)
    return made, alone


def _behind_openings(body: BodyShape, found: list[Wheel], housing: float, inner: float):
    """Places on floor and wheel housings below the openings from above, for the checks."""
    for cut in (c for c in body.cuts if c.view == "plan" and not c.name.endswith("-right")):
        middle = (cut.rear + cut.front) / 2
        for floor in body.floors:
            if middle < body.windshield[0][0] - 200:
                body.inside[f"floor below {cut.name}"] = (middle, 0.0, floor(middle))
    for w in (w for w in found if w.side > 0):
        y = w.centre_y - w.width / 2 - inner + 10
        top = w.radius + w.radius + housing
        if top + WALL + 10 < body.traced.upper(w.x, y):
            body.inside[f"housing {w.name}"] = (w.x, y, top)


def _joined(name: str, tools: list[str], made: list[dict]) -> list[str]:
    """One tool instead of many, because the kernel repeats a cut for each tool to check it."""
    if len(tools) > 1:
        made.append(steps.combine("union", name, tools[0], tools[1:]))
        return [name]
    return tools


def _assumed(inputs, body: BodyShape, half, wall, bow, lean) -> list[dict]:
    """Outer skin and room inside it, both from the feature lines."""
    made = lofts("skin", body.spans, lambda x: _profile(body, left_points(body, x)))
    made.append(_ends("ends", body, half, bow, lean, 0))
    extra, skin = accents.recipe_steps(inputs, body, "skin")
    made += extra
    made.append(steps.combine("intersect", "outer", skin, ["ends"]))
    ends = body.nose - wall + OVERRUN, body.tail + wall - OVERRUN
    breaks = [span[0] for span in body.spans[1:]]
    breaks = [ends[0], *(x for x in breaks if ends[1] + 40 < x < ends[0] - 40), ends[1]]
    spans = [spread(a, b, SPACING, 5, 9) for a, b in zip(breaks, breaks[1:], strict=False)]
    made += lofts("hollow", spans, lambda x: _inner_profile(body, x, wall))
    made.append(_ends("inner-ends", body, half, bow, lean, wall))
    made.append(steps.combine("intersect", "room", "hollow", ["inner-ends"]))
    return made


def recipe_steps(inputs: Inputs) -> tuple[BodyShape, list[dict]]:
    body = shape(inputs)
    half, height = inputs.find("body_width") / 2, inputs.find("height")
    wall = inputs.assume("wall_thickness", WALL, DESIGN)
    if body.traced is not None:
        bow, lean = max(f(half) for f in body.traced.setbacks), 0.0
        made = outlines.volumes(body.traced, "skin")
        extra, outer = accents.recipe_steps(inputs, body, "skin")
        whole_skin = outer
        made += extra + outlines.volumes(body.traced, "room", wall)
    else:
        bow = inputs.assume("end_bow", 110.0, SHAPE)
        lean = inputs.assume("end_lean", 60.0, SHAPE)
        made, outer = _assumed(inputs, body, half, wall, bow, lean), "outer"
    # The cavity is the room less the floor plate and the wheel housings.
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
        room = inputs.assume("wheel_arch_clearance", ARCH_MM, DESIGN)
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
            if w.side > 0:
                body.arches[w.name.removesuffix("-left")] = w.x, w.radius, radius
            arches.append(
                steps.axle_cylinder(f"arch-{w.name}", w.x, w.radius, radius, w.side * inner, far)
            )
    openings, alone = _windows(inputs, body, half)
    steps.end_apart(openings)
    if body.traced is not None and found:
        _behind_openings(body, found, room + lining, room + lining)
    whole = "cavity" if kept else "room"
    if body.traced is not None:
        # Carving the housings out of the room leaves imprecise seams on its curved wall. Adding
        # them to the hollow shell does not.
        made.append(steps.combine("cut", "shell", outer, ["room"]))
        outer = "shell"
        if alone:
            # Before anything is put inside, so that no such opening can reach it.
            bays = [s for s in openings if s["id"] in alone]
            made += bays
            joined = _joined("bays", [s["id"] for s in bays], made)
            made.append(steps.combine("cut", "open-shell", "shell", joined))
            outer = "open-shell"
        if kept:
            (inner,) = _joined("kept", kept, made)
            made.append(steps.combine("intersect", "kept-inside", inner, ["skin"]))
            made.append(steps.combine("union", "lined", outer, ["kept-inside"]))
            outer = "lined"
    elif kept:
        made.append(steps.combine("cut", "cavity", "room", _joined("kept", kept, made)))
    cutters = arches + [s for s in openings if s["id"] not in alone]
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
    ids = [c["id"] for c in cutters]
    if body.traced is not None:
        jambs, more = panels.jamb_steps(inputs, body, whole_skin)
        made += jambs
        ids += more
    made += cutters
    last = "body" if body.traced is not None else "opened"
    if ids:
        joined = _joined("openings", ids, made)
        made.append(steps.combine("cut", last, outer, joined))
        outer = last
    if body.traced is None:
        made.append(steps.combine("cut", "body", outer, [whole]))
    return body, made
