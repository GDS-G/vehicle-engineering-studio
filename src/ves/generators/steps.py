"""Recipe steps for shapes drawn in one vehicle plane. All arguments use VES axes."""

from __future__ import annotations

import math

from ves.generators import fair

MOST_TOOLS = 64  # Limit of one recipe step.
LONG_MM = 60.0  # Longer than between two points on any finished curve.
STRAIGHT_MM = 0.01
APART_MM = 10.0  # Between the tops of two tools from above.
HALF = math.sqrt(0.5)
FACING_X = [0.5, 0.5, 0.5, 0.5]  # Sketch x to +Y, sketch y to +Z, normal to +X.
FACING_Y = [-HALF, 0.0, 0.0, HALF]  # Sketch x to +X, sketch y to -Z, normal to +Y.


def _points(points) -> list[list[float]]:
    return [[round(float(a), 4), round(float(b), 4)] for a, b in points]


def polygon(points) -> dict:
    return {"kind": "polygon", "points": _points(points)}


def smooth(points, ends=()) -> dict:
    """A closed line through finished points: one curve from each corner to the next.

    On a curve the points lie close together, so a long piece between two of them is straight. A
    curve also ends where it would swing out of a straight piece, and at each of `ends`, where
    another part shares only the piece from there on.
    """
    points = _points(points)
    count, marks = len(points), set(fair.sharp(points))
    marks |= {points.index(p) for p in _points(ends)}
    long = [math.dist(p, points[(i + 1) % count]) > LONG_MM for i, p in enumerate(points)]
    marks = sorted(marks | {j % count for i in range(count) if long[i] for j in (i, i + 1)})
    if count < 4 or len(marks) == count:
        return polygon(points)
    if not marks:
        # The closed curve has no ends, so look at it with a few points more at both of them.
        around = [points[i % count] for i in range(-4, count + 5)]
        if (corner := fair.swung(around)) is None:
            return {"kind": "closed_spline", "points": points}
        marks = [(corner - 4) % count]
    if len(marks) == 1:  # The kernel wants two pieces.
        marks = sorted({*marks, (marks[0] + count // 2) % count})
    segments, left = [], list(zip(marks, [*marks[1:], marks[0] + count], strict=True))
    while left:
        a, b = left.pop(0)
        run = [points[i % count] for i in range(a, b + 1)]
        if (corner := fair.swung(run)) is not None:
            left[:0] = [(a, a + corner), (a + corner, b)]
            continue
        if max(fair.nearest(p, [run[0], run[-1]])[0] for p in run) < STRAIGHT_MM:
            segments.append({"kind": "line", "to": run[-1]})
        else:
            segments.append({"kind": "spline", "through": run[1:-1], "to": run[-1]})
    return {"kind": "curve", "start": points[marks[0]], "segments": segments}


def halves(marks: list[int], count: int) -> list[int]:
    """Two places at which a closed line with one corner or none is cut into curves."""
    first = marks[0] if marks else 0
    return sorted({first, (first + count // 2) % count})


def alike(rings, marks) -> list[dict]:
    """Two or more lines with points one by one beside each other, cut at the same corners.

    The points lie close together, also on straight pieces.
    """
    rings, count = [_points(r) for r in rings], len(rings[0])
    marks = sorted(marks)
    if len(marks) < 2:
        marks = halves(marks, count)
    found = [{"kind": "curve", "start": r[marks[0]], "segments": []} for r in rings]
    for a, b in zip(marks, [*marks[1:], marks[0] + count], strict=True):
        runs = [[r[i % count] for i in range(a, b + 1)] for r in rings]
        straight = all(
            max(fair.nearest(p, [run[0], run[-1]])[0] for p in run) < STRAIGHT_MM for run in runs
        )
        for line, run in zip(found, runs, strict=True):
            if straight or len(run) == 2:
                line["segments"].append({"kind": "line", "to": run[-1]})
            else:
                line["segments"].append({"kind": "spline", "through": run[1:-1], "to": run[-1]})
    return found


def _ends(a: float, b: float) -> list[float]:
    """Rounded before the distance is taken, so that tools which end level are exactly level."""
    return sorted((round(float(a), 4), round(float(b), 4)))


def _extrude(name: str, profile: dict, origin, rotation, distance: float) -> dict:
    placement = {"translation_mm": [round(float(v), 4) for v in origin], "rotation_xyzw": rotation}
    return {
        "op": "extrude",
        "id": name,
        "profile": profile,
        "placement": placement,
        "distance": round(distance, 4),
    }


def along_x(name: str, points, x0: float, x1: float) -> dict:
    """points are (y, z)."""
    low, high = _ends(x0, x1)
    return _extrude(name, polygon(points), (low, 0, 0), FACING_X, high - low)


def across(name: str, profile: dict, y0: float, y1: float) -> dict:
    """profile is drawn in (x, -z), the sketch axes of a plane facing the left side."""
    low, high = _ends(y0, y1)
    return _extrude(name, profile, (0, low, 0), FACING_Y, high - low)


def smooth_x(name: str, points, x0: float, x1: float) -> dict:
    """Like `along_x`, for a finished line with smooth curves."""
    low, high = _ends(x0, x1)
    return _extrude(name, smooth(points), (low, 0, 0), FACING_X, high - low)


def along_y(name: str, points, y0: float, y1: float) -> dict:
    """points are (x, z)."""
    return across(name, polygon([(x, -z) for x, z in points]), y0, y1)


def smooth_y(name: str, points, y0: float, y1: float) -> dict:
    """Like `along_y`, for a finished line with smooth curves."""
    return across(name, smooth([(x, -z) for x, z in points]), y0, y1)


def along_z(name: str, profile: dict, z0: float, z1: float) -> dict:
    """profile is drawn in (x, y)."""
    low, high = _ends(z0, z1)
    return _extrude(name, profile, (0, 0, low), [0.0, 0.0, 0.0, 1.0], high - low)


def end_apart(tools: list[dict]):
    """Lets tools from above end at different heights, all of them above the car.

    Where the tops of two joined tools differ by a rounding error, a wall of 0.0001 mm stays between
    them, and the kernel does not come back from measuring it.
    """
    upright = [t for t in tools if t["op"] == "extrude" and t["placement"]["rotation_xyzw"][3] == 1]
    for i, tool in enumerate(upright):
        tool["distance"] = round(tool["distance"] + i * APART_MM, 4)


def section(profile: dict, x: float) -> dict:
    """Loft section across the vehicle; the profile is drawn in (y, z)."""
    placement = {"translation_mm": [round(x, 4), 0, 0], "rotation_xyzw": FACING_X}
    return {"profile": profile, "placement": placement}


def level(profile: dict, z: float) -> dict:
    """Loft section seen from above; the profile is drawn in (x, y)."""
    placement = {"translation_mm": [0, 0, round(z, 4)], "rotation_xyzw": [0.0, 0.0, 0.0, 1.0]}
    return {"profile": profile, "placement": placement}


def rectangle(a0: float, a1: float, b0: float, b1: float):
    return [(a0, b0), (a1, b0), (a1, b1), (a0, b1)]


def box(name: str, x, y, z) -> dict:
    return along_x(name, rectangle(*sorted(y), *sorted(z)), *x)


def axle_cylinder(name: str, x: float, z: float, radius: float, y0: float, y1: float) -> dict:
    low, high = _ends(y0, y1)
    profile = {"kind": "circle", "radius": round(radius, 4)}
    return _extrude(name, profile, (x, low, z), FACING_Y, high - low)


def through_plate(name: str, bottom, top, outline, depth: float) -> dict:
    """Prism square to a sloping plate given by two (x, z) points on the centre plane.

    outline is (y, distance up the slope from bottom). The prism reaches depth to each side.
    """
    dx, dz = top[0] - bottom[0], top[1] - bottom[1]
    size = math.hypot(dx, dz)
    ux, uz = dx / size, dz / size
    # Columns of the rotation: sketch x to +Y, sketch y up the slope, normal square to both.
    m = [[0, ux, uz], [1, 0, 0], [0, uz, -ux]]
    origin = (bottom[0] - uz * depth, 0, bottom[1] + ux * depth)
    return _extrude(name, polygon(outline), origin, quaternion(m), 2 * depth)


def quaternion(m) -> list[float]:
    """Unit quaternion of a rotation matrix; the largest part is found first for accuracy."""
    squares = [
        1 + m[0][0] - m[1][1] - m[2][2],
        1 - m[0][0] + m[1][1] - m[2][2],
        1 - m[0][0] - m[1][1] + m[2][2],
        1 + m[0][0] + m[1][1] + m[2][2],
    ]
    i = squares.index(max(squares))
    s = math.sqrt(squares[i]) * 2
    a, b, c = m[2][1] - m[1][2], m[0][2] - m[2][0], m[1][0] - m[0][1]
    d, e, f = m[0][1] + m[1][0], m[0][2] + m[2][0], m[1][2] + m[2][1]
    q = [
        [s / 4, d / s, e / s, a / s],
        [d / s, s / 4, f / s, b / s],
        [e / s, f / s, s / 4, c / s],
        [a / s, b / s, c / s, s / 4],
    ][i]
    size = math.hypot(*q)
    return [v / size for v in q]


def combine(op: str, name: str, target: str, tools: list[str]) -> dict:
    return {"op": op, "id": name, "target": target, "tools": tools}


def combine_all(op: str, name: str, target: str, tools: list[str]) -> list[dict]:
    """Like combine, in as many steps as the recipe's limit on tools needs."""
    made = []
    while len(tools) > MOST_TOOLS:
        made.append(combine(op, f"{name}-{len(made) + 1}", target, tools[:MOST_TOOLS]))
        target, tools = made[-1]["id"], tools[MOST_TOOLS:]
    return [*made, combine(op, name, target, tools)]


def moved(step: str, target: str, by) -> dict:
    """A copy of an earlier step, moved in a straight line."""
    turned = [0, 0, 0, 1]
    transform = {"translation_mm": [round(v, 6) for v in by], "rotation_xyzw": turned}
    return {"op": "place", "id": step, "target": target, "transform": transform}
