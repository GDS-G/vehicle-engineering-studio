"""Extra feature lines: slim ridges and grooves on the skin, in any direction and of any length.

Each line becomes its own loft that is joined to the skin or cut from it. The main lofts stay as
they are, so one more line never changes the rest of the body. A crest that ends on the surface
sinks just below it there, so the line fades out without a step.
"""

from __future__ import annotations

import math

from ves.generators import steps
from ves.generators.blueprint import AccentLine
from ves.generators.body_shape import BodyShape, signed_distance
from ves.generators.curves import Knot, spread, through
from ves.generators.inputs import Inputs

SINK = 2.0  # The foot of a line ends this far past the skin, which is known to about 2 mm.
BACK = 25.0  # Solid part of a ridge below the skin, or of a groove cutter above it.
DEEPEST_GROOVE = 18.0  # Leaves at least 12 mm of the 30 mm wall.
PIECE = 1500.0  # Longest single loft along a line.


def _add(a, b, scale=1.0):
    return tuple(p + q * scale for p, q in zip(a, b, strict=True))


def _dot(a, b):
    return sum(p * q for p, q in zip(a, b, strict=True))


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _unit(a):
    size = math.hypot(*a)
    return tuple(v / size for v in a)


def outward(body: BodyShape, point) -> tuple[float, float, float]:
    """Direction square to the skin near a point."""
    return _unit(
        [
            signed_distance(body, _add(point, axis, 2))
            - signed_distance(body, _add(point, axis, -2))
            for axis in ((1, 0, 0), (0, 1, 0), (0, 0, 1))
        ]
    )


def height(body: BodyShape, point, normal) -> float:
    """Distance of a point from the skin along a direction, positive outside."""
    total = 0.0
    for _ in range(12):
        here = _add(point, normal, -total)
        value = signed_distance(body, here)
        if abs(value) < 1e-3:
            break
        slope = (signed_distance(body, _add(here, normal, 1)) - value) or 1.0
        total += value / max(slope, 0.2)
    return total


def crest(line: AccentLine):
    """The line by its own length: a function giving a point, and the total length."""
    lengths = [0.0]
    for a, b in zip(line.points, line.points[1:], strict=False):
        lengths.append(lengths[-1] + math.dist(a, b))
    parts = [
        through(Knot(s, p[i]) for s, p in zip(lengths, line.points, strict=True)) for i in range(3)
    ]
    return (lambda s: tuple(part(s) for part in parts)), lengths[-1]


def _section(body: BodyShape, line: AccentLine, at, total: float, s: float, raised: bool):
    """Origin, axes and the five corners (across, outward) of the section at one length."""
    point = at(s)
    along = _unit(_add(at(min(s + 2, total)), at(max(s - 2, 0)), -1))
    normal = outward(body, point)
    normal = _unit(_add(normal, along, -_dot(normal, along)))
    across = _cross(normal, along)
    sign = 1 if raised else -1
    rise = height(body, point, normal)
    foot = _add(point, normal, -rise)
    sides = [
        -rise - height(body, _add(foot, across, side * line.reach), normal) - sign * SINK
        for side in (-1, 1)
    ]
    # Near its end a line is lower than the sink; let the crest pass through the skin there.
    top = -SINK * sign * (1 - min(max(sign * rise, 0) / (3 * SINK), 1))
    back = sign * min(sign * v for v in (*sides, -rise)) - sign * BACK
    corners = [
        (-line.reach, sides[0]),
        (-line.reach, back),
        (line.reach, back),
        (line.reach, sides[1]),
        (0.0, top),
    ]
    if not raised:
        corners.reverse()
    return point, across, normal, along, corners


def _placed(point, across, normal, along, corners, mirrored: bool) -> dict:
    if mirrored:
        point, across, normal, along = (
            (v[0], -v[1], v[2]) for v in (point, _add((0, 0, 0), across, -1), normal, along)
        )
        corners = [(-a, b) for a, b in reversed(corners)]
    rotation = steps.quaternion(
        [list(row) for row in zip(across, normal, along, strict=True)],
    )
    placement = {"translation_mm": [round(v, 4) for v in point], "rotation_xyzw": rotation}
    return {"profile": steps.polygon(corners), "placement": placement}


def recipe_steps(inputs: Inputs, body: BodyShape, skin: str) -> tuple[list[dict], str]:
    """Steps for every extra line, and the ID of the skin that carries them."""
    made, ridges, grooves = [], [], []
    for name, line in sorted(inputs.blueprint.accent_lines.items()):
        at, total = crest(line)
        rises = [height(body, p, outward(body, p)) for p in (at(total * i / 24) for i in range(25))]
        raised = max(rises) > -min(rises)
        if min(max(rises), -min(rises)) > SINK:
            inputs.skip(f"accent-{name}", ["a crest that stays on one side of the surface"])
            continue
        if max(abs(r) for r in rises) < 2 * SINK:
            inputs.skip(f"accent-{name}", ["a crest at least 4 mm from the surface"])
            continue
        if min(rises) < -DEEPEST_GROOVE:
            inputs.skip(f"accent-{name}", [f"a groove no deeper than {DEEPEST_GROOVE:g} mm"])
            continue
        pieces = math.ceil(total / PIECE)
        ends = [total * i / pieces for i in range(pieces + 1)]
        for a, b in zip(ends, ends[1:], strict=False):
            sections = [
                _section(body, line, at, total, -s, raised) for s in spread(-a, -b, 110, 5, 9)
            ]
            for side in ("left", "right"):
                step = f"accent-{name}-{len(made) + 1}-{side}"
                placed = [_placed(*s, mirrored=side == "right") for s in sections]
                made.append({"op": "loft", "id": step, "sections": placed})
                (ridges if raised else grooves).append(step)
        body.accents[name] = [at(total * i / 24) for i in range(25)]
    for op, name, tools in (("union", "skin-ridged", ridges), ("cut", "skin-lined", grooves)):
        if tools:
            made += steps.combine_all(op, name, skin, tools)
            skin = name
    return made, skin
