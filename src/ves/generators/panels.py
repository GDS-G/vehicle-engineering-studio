"""Doors, hood and other panels as parts of their own, cut from the same skin as the body.

A panel is a closed line in one view: the middle of the gap around it. The panel ends half a gap
inside that line and the body half a gap outside it, both measured along the skin. So two
neighbours share one line and can neither overlap nor drift apart. For now a panel is its outer
sheet alone; folded edges, inner panels and hinges are missing.
"""

import math
from dataclasses import dataclass, field

from ves.generators import accents, outlines, steps
from ves.generators.body_shape import PANEL_GAP_MM, WALL, BodyShape
from ves.generators.curves import offset_inward, spread
from ves.generators.inputs import Inputs

Flat = tuple[float, float]
Ring = list[Flat]
CORNER = 0.8  # Cosine of the turn from which a line has a corner.
CORNER_MM = 5.0  # From a corner to the places where its gap is measured.
BESIDE_MM = 100.0  # Lines closer together over less than this only meet.
SHEET_MM = 1.0
STEEPEST = 3.0  # Steeper skin than this is not measured by its slope; the drawing hardly shows it.
CLOSE_MM = 40.0  # Pieces of a panel line in which the slope of the skin is looked at.
UNEVEN_MM = 0.03
MIDDLE_MM = 40.0  # A panel of one side ends this far from the centre plane.
TITLES = {
    "hood": "Hood",
    "trunk": "Trunk lid",
    "front_door": "Front door",
    "rear_door": "Rear door",
    "front_bumper": "Front bumper",
    "rear_bumper": "Rear bumper",
}


@dataclass
class Seam:
    """One closed panel line on the skin, and what else opens the panel inside it."""

    name: str  # Of the outline.
    kind: str | None
    view: str  # "side" or "plan".
    ring: Ring  # Middle of the gap, anticlockwise.
    sides: tuple[int, ...]  # 1 left, -1 right, 0 one part across the centre plane.
    windows: dict[str, Ring] = field(default_factory=dict)
    # A part that belongs to the body ends on the line itself and touches the body at these places.
    touching: list[Flat] = field(default_factory=list)
    called: str | None = None  # Name of the part, if the name of the outline is taken.

    def part(self, side: int) -> str:
        return (self.called or self.name) + {1: "-left", -1: "-right", 0: ""}[side]

    def title(self, side: int) -> str:
        title = TITLES.get(self.kind) or self.name.replace("-", " ").capitalize()
        return title + {1: ", left", -1: ", right", 0: ""}[side]


def named(seams: list[Seam], taken: set[str]) -> dict[str, str]:
    """Gives every part a name of its own, and returns the outlines whose name was taken.

    A hood drawn as `body` would otherwise take the place of the body, and one drawn as
    `front-door-left` that of a door.
    """
    changed, taken = {}, set(taken)
    for seam in seams:
        while taken & {seam.part(side) for side in seam.sides}:
            seam.called = f"panel-{seam.called or seam.name}"
            changed[seam.name] = seam.called
        taken |= {seam.part(side) for side in seam.sides}
    return changed


def as_one(first: Ring, second: Ring, near: float) -> tuple[Ring, Ring, float]:
    """Two lines that run side by side within `near`, joined to one line there, and the distance."""

    def nearest(p: Flat, ring: Ring) -> tuple[float, Flat]:
        found = []
        for a, b in zip(ring, ring[1:] + ring[:1], strict=True):
            way = b[0] - a[0], b[1] - a[1]
            size = way[0] ** 2 + way[1] ** 2
            t = ((p[0] - a[0]) * way[0] + (p[1] - a[1]) * way[1]) / size if size else 0.0
            at = tuple(v + min(max(t, 0.0), 1.0) * w for v, w in zip(a, way, strict=True))
            found.append((math.dist(p, at), at))
        return min(found)

    def side_by_side(ring: Ring, other: Ring) -> dict[int, Flat]:
        close = {i: nearest(p, other) for i, p in enumerate(ring)}
        close = {i: at for i, (away, at) in close.items() if away <= near}
        # Two lines that only cross or meet in a point stay as they are.
        size = math.fsum(
            math.dist(ring[i], ring[i - 1]) for i in close if (i - 1) % len(ring) in close
        )
        return close if size > BESIDE_MM else {}

    def with_corners(ring: Ring, other: Ring) -> Ring:
        """The line bends exactly where the corners of the other one are, not beside them."""
        found = []
        for a, b in zip(ring, ring[1:] + ring[:1], strict=True):
            away = [nearest(p, [a, b]) for p in other]
            on_it = {
                at for d, at in away if d <= near and min(math.dist(at, a), math.dist(at, b)) > 1
            }
            found += [a, *sorted(on_it, key=lambda at: math.dist(a, at))]
        return _close_set(found)

    first, second = with_corners(first, second), with_corners(second, first)
    close = side_by_side(first, second)
    if not close:
        return first, second, 0.0
    apart = max(math.dist(first[i], at) for i, at in close.items())
    middle = [
        tuple((v + w) / 2 for v, w in zip(p, close[i], strict=True)) if i in close else p
        for i, p in enumerate(first)
    ]
    found = side_by_side(second, first)
    return middle, [nearest(p, middle)[1] if i in found else p for i, p in enumerate(second)], apart


def strip(first: Ring, second: Ring, most: float) -> float:
    """Widest place of the skin left between two lines where they run side by side within `most`."""
    ring, wide, size = _close_set(first), 0.0, 0.0
    for a, b in zip(ring, ring[1:] + ring[:1], strict=True):
        middle, way = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2), (b[0] - a[0], b[1] - a[1])
        long = math.hypot(*way)
        for c, d in zip(second, second[1:] + second[:1], strict=True):
            run = d[0] - c[0], d[1] - c[1]
            far = math.hypot(*run)
            if not long or not far or abs(math.sumprod(way, run)) < 0.95 * long * far:
                continue  # Round a corner the lines are close, but not beside each other.
            along = math.sumprod((middle[0] - c[0], middle[1] - c[1]), run) / far**2
            away = abs((middle[0] - c[0]) * run[1] - (middle[1] - c[1]) * run[0]) / far
            if 0 <= along <= 1 and 0.05 < away < most:
                wide, size = max(wide, away), size + long
                break
    return wide if size > BESIDE_MM else 0.0


def area(ring: Ring) -> float:
    return sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(ring, ring[1:] + ring[:1], strict=True))


def _planned(body: BodyShape, view: str, p: Flat) -> float:
    """Where the outer skin is planned behind a point of a view: half width, or height."""
    traced = body.traced
    x = min(max(p[0], traced.tail + 20), traced.nose - 20)
    if view == "plan":
        return traced.upper(x, min(abs(p[1]), traced.plan(x)))
    found = outlines.side_skin(body, x, p[1])
    return 0.0 if found is None else found


def _name(view: str, p: Flat) -> str:
    return f"{view} {p[0]:.3f} {p[1]:.3f}"


def _skin(body: BodyShape, view: str, p: Flat) -> tuple[float, float, float]:
    """Place of the skin behind a point of a view and its two slopes, as built if known."""
    if (found := body.relief.get(_name(view, p))) is not None:
        return found
    ahead, behind, up, down = (
        _planned(body, view, (p[0] + a, p[1] + b)) for a, b in ((3, 0), (-3, 0), (0, 3), (0, -3))
    )
    return _planned(body, view, p), (ahead - behind) / 6, (up - down) / 6


def on_skin(body: BodyShape, seam: Seam, p: Flat, side: int) -> tuple[float, float, float]:
    depth = _skin(body, seam.view, p)[0]
    return (p[0], p[1], depth) if seam.view == "plan" else (p[0], side * depth, p[1])


def _lean(body: BodyShape, view: str, p: Flat, way: Flat) -> float:
    """Share of a way along the skin that a view shows, in one direction."""
    _, along, up = _skin(body, view, p)
    slope = (along * way[0] + up * way[1]) / math.hypot(*way)
    return 1 / math.hypot(1, min(abs(slope), STEEPEST))


def _close_set(ring: Ring) -> Ring:
    """The same line with points close enough to follow a skin that turns along a straight piece."""
    found = []
    for a, b in zip(ring, ring[1:] + ring[:1], strict=True):
        count = max(1, math.ceil(math.dist(a, b) / CLOSE_MM))
        found += [
            tuple(p + (q - p) * k / count for p, q in zip(a, b, strict=True)) for k in range(count)
        ]
    return found


def set_back(body: BodyShape, view: str, ring: Ring, distance: float) -> Ring:
    """The line moved inward (or outward, if negative) by a distance along the skin."""
    if area(ring) < 0:
        ring = ring[::-1]
    corners = set(ring)
    ring = _close_set(ring)
    inner = offset_inward(ring, [1.0] * len(ring))
    ways = [(q[0] - p[0], q[1] - p[1]) for p, q in zip(ring, inner, strict=True)]
    leans = [_lean(body, view, p, way) for p, way in zip(ring, ways, strict=True)]
    # A gap in the skin turns gently also where the skin has an edge.
    count = len(ring)
    shares = [(leans[i - 1] + 2 * leans[i] + leans[(i + 1) % count]) / 4 for i in range(count)]
    moved = offset_inward(ring, [distance * s for s in shares])
    # A point between two others that a straight line gives as well only costs faces.
    kept = []
    for i, p in enumerate(moved):
        a, b = kept[-1] if kept else moved[i - 1], moved[(i + 1) % count]
        size = math.dist(a, b)
        off = abs((b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])) / size
        if ring[i] in corners or off > UNEVEN_MM:
            kept.append(p)
    return kept


def normal(body: BodyShape, seam: Seam, p: Flat, side: int) -> tuple[float, float, float]:
    """Outward from the skin at one place."""
    _, *along = _skin(body, seam.view, p)
    # Square to the skin, so a slope counts against the way it rises.
    a, b = (-min(max(v, -STEEPEST), STEEPEST) for v in along)
    size = math.hypot(a, b, 1)
    if seam.view == "plan":
        return a / size, b / size, 1 / size
    return a / size, side / size, b / size


def inward(body: BodyShape, seam: Seam, side: int) -> list[float]:
    """The way from the skin into the vehicle, as the mean over the panel."""
    middle = [math.fsum(p[i] for p in seam.ring) / len(seam.ring) for i in (0, 1)]
    spots = [
        tuple(m + (v - m) * share for v, m in zip(p, middle, strict=True))
        for p in seam.ring
        for share in (0.3, 0.6, 0.9)
    ]
    found = [normal(body, seam, p, side) for p in spots]
    mean = [math.fsum(n[i] for n in found) for i in range(3)]
    if len(seam.sides) == 1:
        mean[1] = 0.0
    size = math.hypot(*mean)
    return [-v / size for v in mean]


def thinnest(body: BodyShape, seam: Seam, side: int) -> float:
    """Share of the sheet that is left where the skin leans most against the way it was moved."""
    way = inward(body, seam, side)
    ring = [tuple(m) for m in seam.ring]
    return min(
        -sum(a * b for a, b in zip(way, normal(body, seam, p, side), strict=True)) for p in ring
    )


def skin_steps(inputs: Inputs, body: BodyShape) -> tuple[list[dict], str]:
    """The outer skin with its pressed lines, and the ID of its last step."""
    extra, last = accents.recipe_steps(inputs, body, "skin")
    return [*outlines.volumes(body.traced, "skin"), *extra], last


def recipe_steps(inputs: Inputs, body: BodyShape, seam: Seam, side: int) -> list[dict]:
    """One panel: the skin inside its line, less everything deeper than the sheet."""
    traced = body.traced
    if seam.touching:
        gap = 0.0
        sheet = inputs.assume("wall_thickness", WALL, "The same wall as the body beside it")
    else:
        gap = inputs.assume("panel_gap", PANEL_GAP_MM, "Between two parts, measured along the skin")
        sheet = inputs.assume(
            "sheet_thickness", SHEET_MM, "Outer sheet of a panel, without its edges"
        )
    made, skin = skin_steps(inputs, body)
    # A copy of the skin moved inward has every line of it and can never stand out through it,
    # which a second loft with other sections does.
    way = inward(body, seam, side)
    made += [steps.moved("deeper", skin, [sheet * v for v in way])]
    ring = set_back(body, seam.view, seam.ring, gap / 2)
    far = traced.half + 100
    # From above only the upper skin belongs to the panel, not the underside of the vehicle.
    low = min(_skin(body, seam.view, p)[0] for p in ring) - 2 * WALL if seam.view == "plan" else 0.0

    def tool(name: str, line: Ring) -> dict:
        if seam.view == "plan":
            return steps.along_z(name, steps.polygon(line), low, traced.high + 100)
        return steps.along_y(name, line, *sorted((side * MIDDLE_MM, side * far)))

    made += [
        tool("seam", ring),
        steps.combine("intersect", "field", skin, ["seam"]),
        steps.combine("cut", "sheet", "field", ["deeper"]),
    ]
    holes = [tool(name, line) for name, line in seam.windows.items()]
    if seam.view == "side":
        for name, (x, z, radius) in body.arches.items():
            if outlines.clearance((x, z), ring) < radius:
                holes.append(
                    steps.axle_cylinder(
                        f"arch-{name}", x, z, radius, *sorted((side * MIDDLE_MM, side * far))
                    )
                )
    if holes:
        made += [*holes, steps.combine("cut", "panel", "sheet", [h["id"] for h in holes])]
    return made


def places(body: BodyShape, seam: Seam, side: int) -> dict[str, tuple]:
    """Points on the skin along the line of a panel, where nothing else cuts its edge away."""
    if seam.touching:
        return {f"{i}": (on_skin(body, seam, p, side), p) for i, p in enumerate(seam.touching)}
    spots, ring = {}, seam.ring
    size = sum(math.dist(a, b) for a, b in zip(ring, ring[1:] + ring[:1], strict=True))
    for i, (a, b) in enumerate(zip(ring, ring[1:] + ring[:1], strict=True)):
        count = max(1, round(24 * math.dist(a, b) / size))
        for t in spread(0, 1, 1, count + 2, count + 2)[1:-1]:
            spots[f"{i}-{t:.2f}"] = a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t
    for i, p in enumerate(ring):
        before, after = ring[i - 1], ring[(i + 1) % len(ring)]
        ways = [(q[0] - p[0], q[1] - p[1]) for q in (before, after)]
        sizes = [math.hypot(*w) for w in ways]
        if -math.sumprod(*ways) / math.prod(sizes) < CORNER:
            for name, way, long in zip("ab", ways, sizes, strict=True):
                near = min(CORNER_MM, long / 2) / long
                spots[f"corner-{i}{name}"] = p[0] + way[0] * near, p[1] + way[1] * near
    arches = body.arches.values() if seam.view == "side" else ()
    found = {}
    for name, p in spots.items():
        if any(math.dist(p, (x, z)) < r + 2 * PANEL_GAP_MM for x, z, r in arches):
            continue
        if any(outlines.clearance(p, w) < 2 * PANEL_GAP_MM for w in seam.windows.values()):
            continue
        found[name] = on_skin(body, seam, p, side), p
    return found


def looked_at(body: BodyShape, seam: Seam) -> dict[str, list]:
    """Places where the built skin must be known: along the line, and where gaps are measured."""
    spots = [*_close_set(seam.ring), *(flat for _, flat in places(body, seam, 1).values())]
    return {_name(seam.view, p): [seam.view, list(p)] for p in spots}
