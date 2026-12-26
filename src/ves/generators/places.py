"""Where a finished vehicle has to be looked at for the build rules.

Every place comes from a line that the generator cut along. Where it has none, or had to assume
one, the place is left out with the reason. Formats: `ves.buildrules.subject`.
"""

import itertools
import math
from collections.abc import Iterable

from ves.generators import curves, outlines, panels
from ves.generators.body_shape import WALL, BodyShape

Flat = tuple[float, float]
LOOK_MM = 0.4  # Below the skin, in the middle of a sheet of 1 mm.
CORNER_DEGREES = 10.0  # As in `ves.cad.fit`: from here on a turn is a corner or a bend.
# The kernel's box of a curved face also holds the points that steer it, which lay 16 mm outside the
# hood of a sedan. A panel is one solid, so nothing else gets into a box that is too large.
ROUND_IT_MM = 200.0
BESIDE_MM = 60.0  # `ves.cad` looks this far for the neighbour of an edge.
REACH_MM = 30.0
END_MM = 5.0  # The guide of the roof edge ends this far before the corners of the windshield.
INSIDE_MM = 4 * WALL  # Seen from the side, a leaning wall is thicker.
FACETS = 3.0  # Degrees. A wheel arch as a line.
BEND_MM = 300.0  # A bend to the inside turns within this length. A longer one is a curve.
REASON = 2000  # Letters that a reason in `subject.json` may have.


NOT_BUILT = (  # What the generator does not make yet, so that nobody looks for it in vain.
    ("slope", "slope-to-firewall", "No firewall and no slope below the windshield are built yet"),
    (
        "ledge",
        "windshield-ledge",
        "The windshield opening is cut straight, without a ledge, so far",
    ),
)


class LeftOut(Exception):
    """The generator has no exact line for a place."""


class NoGap(LeftOut):
    """The place does not exist, so nothing is missing without it."""


def found(
    made, measured: dict | None, built: Iterable[str] = (), failure: str = ""
) -> tuple[list[dict], list[dict]]:
    """The places on the built parts, and those that the build cannot state, each with its reason.

    `measured` is of `measure`. Without it measuring failed with `failure`, and `built` names the
    parts that exist: no seam can be stated then, and the other places need no measuring. A welded
    panel has no gap, so it is in neither list.
    """
    there = set(built) if measured is None else set(measured["parts"])
    if made.body is None:
        return [], []

    def seam(part: str) -> dict:
        if made.panels[part][0].touching:
            raise NoGap("It is welded to the body and has no gap")
        for name, title in ((part, "part"), ("body", "body")):
            if name not in there:
                raise LeftOut(f"The {title} was not built, so its edge cannot be looked at")
        if measured is None:
            raise LeftOut(f"The parts could not be measured: {failure}"[:REASON])
        return _seam(made, measured, part)

    asked = [
        (f"seam-{part}", "seam", [part, "body"], lambda part=part: seam(part))
        for part in made.panels
    ]
    left = []
    if "body" in there:  # The other places lie on the body alone. Its absence says it all.
        asked += [
            ("trunk-opening", "opening", [], lambda: _trunk(made)),
            ("roof-front-edge", "edge", ["body"], lambda: _roof_edge(made)),
            *(
                (
                    f"door-pillar-{name}",
                    "pillar",
                    ["body"],
                    lambda side=side: _pillar(made.body, side),
                )
                for name, side in (("left", 1), ("right", -1))
            ),
            *(
                (arch["name"], "arch", ["body"], lambda arch=arch: arch["place"])
                for arch in _arches(made)
            ),
        ]
        left += [{"kind": k, "name": n, "parts": [], "reason": why} for k, n, why in NOT_BUILT]
    places = []
    # A rule looks at every place of its kind that is stated, and says of each one left out that
    # nobody looked there. So one unknown seam no longer hides the others.
    for name, kind, parts, look in asked:
        try:
            places.append({"kind": kind, "name": name, **look()})
        except NoGap:
            continue
        except LeftOut as error:
            left.append({"kind": kind, "name": name, "parts": parts, "reason": str(error)})
    return places, left


def _turn(a: Flat, p: Flat, b: Flat) -> float:
    """Degrees to the left at p."""
    u, v = (p[0] - a[0], p[1] - a[1]), (b[0] - p[0], b[1] - p[1])
    return math.degrees(math.atan2(u[0] * v[1] - u[1] * v[0], math.sumprod(u, v)))


def _turns(ring: list[Flat]) -> list[float]:
    count = len(ring)
    return [_turn(ring[i - 1], ring[i], ring[(i + 1) % count]) for i in range(count)]


def _crossings(a: Flat, b: Flat, centre: Flat, radius: float) -> list[float]:
    """Shares of the way from a to b at which it crosses a circle."""
    way, off = (b[0] - a[0], b[1] - a[1]), (a[0] - centre[0], a[1] - centre[1])
    long, half = math.sumprod(way, way), math.sumprod(way, off)
    under = half**2 - long * (math.sumprod(off, off) - radius**2)
    if not long or under <= 0:
        return []
    found = [(-half + sign * math.sqrt(under)) / long for sign in (-1, 1)]
    return [t for t in found if 0 < t < 1]


def _bitten(ring: list[Flat], centre: Flat, radius: float) -> tuple[list[Flat], list[Flat]]:
    """An anticlockwise line without what lies inside a circle, and the new corners."""
    line = []  # Points outside the circle and on it, and whether the line enters or leaves there.
    for a, b in zip(ring, ring[1:] + ring[:1], strict=True):
        if math.dist(a, centre) >= radius:
            line.append((a, None))
        into = math.dist(a, centre) >= radius
        for t in _crossings(a, b, centre, radius):
            line.append(((a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1])), into))
            into = not into
    ends = [i for i, (_, into) in enumerate(line) if into is not None]
    if not ends:
        return ring, []
    if len(ends) != 2:
        raise LeftOut("A wheel arch cuts its line in more than two places")
    enter = next(i for i in ends if line[i][1])
    line = line[enter:] + line[:enter]  # It begins where it enters, and next it leaves.
    (first, _), (last, _) = line[:2]
    start, end = (math.atan2(p[1] - centre[1], p[0] - centre[0]) for p in (first, last))
    sweep = (end - start) % math.tau
    # The panel lies to the left of its line, so its edge runs clockwise round the wheel.
    sweep -= math.tau
    count = max(2, math.ceil(math.degrees(-sweep) / FACETS))
    arc = [
        (
            centre[0] + radius * math.cos(start + sweep * k / count),
            centre[1] + radius * math.sin(start + sweep * k / count),
        )
        for k in range(1, count)
    ]
    return [first, *arc, last, *(p for p, _ in line[2:])], [first, last]


def _bends(ring: list[Flat]) -> int:
    """Stretches of an anticlockwise line that turn to the inside, by a corner's angle within
    `BEND_MM`.

    A long shallow curve to the inside, such as the rear edge of a hood below a curved windshield,
    is no bend: the check reads it as a curve and expects none there.
    """
    turns, count = _turns(ring), len(ring)
    start = next((i for i, t in enumerate(turns) if t > 0), 0)
    found, run = 0, []  # Of the stretch so far: how far along it each place lies, and its turn.
    for k in range(count + 1):
        at = (start + k) % count
        if k == count or turns[at] > 0:
            found += _bent(run)
            run = []
        else:
            way = run[-1][0] + math.dist(ring[at - 1], ring[at]) if run else 0.0
            run.append((way, turns[at]))
    return found


def _bent(run: list[tuple[float, float]]) -> bool:
    """Whether a stretch turns by a corner's angle somewhere within `BEND_MM`."""
    first, turned = 0, 0.0
    for way, turn in run:
        turned += turn
        while way - run[first][0] > BEND_MM:
            turned -= run[first][1]
            first += 1
        if turned <= -CORNER_DEGREES:
            return True
    return False


def _drawn_corners(line) -> list[Flat]:
    points = [tuple(p) for p in line.points]
    marks = curves.corners(points, closed=True) if line.corners is None else line.corners
    return [points[i] for i in marks]


def shape_of(body: BodyShape, seam, drawn: Iterable[Flat]) -> tuple[int, int]:
    """Sharp corners and inward bends that the edge of a panel has by design.

    A corner counts where the drawing has one. One that only the straight pieces of a curve make
    is a fault, which the check has to find.
    """
    ring = panels.edge(body, seam, 1)
    marks = [p for p in drawn]
    if seam.view == "plan":
        marks += [(x, -y) for x, y in marks]
    near = outlines.ONE_LINE_MM + seam.gap.width
    corners = {
        min((math.dist(p, m), p) for p in ring)[1]
        for m in marks
        if min(math.dist(p, m) for p in ring) <= near
    }
    if seam.view == "side":
        for x, z, radius in body.arches.values():
            ring, more = _bitten(ring, (x, z), radius)
            corners |= set(more)
    turns = dict(zip(ring, _turns(ring), strict=True))
    return sum(abs(turns.get(p, 0)) >= CORNER_DEGREES for p in corners), _bends(ring)


def _near(a: dict, b: dict) -> bool:
    return all(
        a["minimum_mm"][i] < b["maximum_mm"][i] + BESIDE_MM
        and b["minimum_mm"][i] < a["maximum_mm"][i] + BESIDE_MM
        for i in range(3)
    )


def edge_shape(made, seam) -> tuple[int, int]:
    return shape_of(made.body, seam, _drawn_corners(made.placed.outlines[seam.name]))


def _seam(made, measured: dict, part: str) -> dict:
    seam, side = made.panels[part]
    if seam.touching:
        raise NoGap("It is welded to the body and has no gap")
    boxes, skin = measured["parts"], measured["skins"][part]
    # Faces that lean too far are not told from the edges of the sheet. The check then finds fewer
    # faces than there are, and says that it could not look there.
    count = min(max(skin["faces"] + skin["leaning"], 1), 64)
    beside = [n for n in made.panels if n != part and n in boxes and _near(boxes[part], boxes[n])]
    corners, bends = edge_shape(made, seam)
    return {
        "source": f"The line {seam.name}, along which the panel and the body were cut",
        "parts": [part, "body", *beside][:32],
        "skin": {
            "minimum_mm": [v - ROUND_IT_MM for v in boxes[part]["minimum_mm"]],
            "maximum_mm": [v + ROUND_IT_MM for v in boxes[part]["maximum_mm"]],
            "facing": outward(made.body, seam, side),
            "within_degrees": skin["within_degrees"],
            "expected_count": count,
        },
        "depth_mm": LOOK_MM,
        "corners": corners,
        "inward_bends": bends,
    }


def outward(body: BodyShape, seam, side: int) -> list[float]:
    return [-v for v in panels.inward(body, seam, side)]


def _trunk(made) -> dict:
    body = made.body
    lids = {f"opening-{s.name}" for s in body.seams if s.kind == "trunk"}
    cuts = [c for c in body.cuts if c.view == "plan"]
    chosen = [c for c in cuts if c.name in lids]
    if not chosen and body.backlight:
        foot = body.backlight[0][0]
        behind = [c for c in cuts if (c.rear + c.front) / 2 < foot]
        chosen = [c for c in behind if min(y for _, y in c.ring) < 0 < max(y for _, y in c.ring)]
        if any(c.front > foot + 1 for c in chosen) or body.added:
            raise LeftOut(
                "One line was drawn for window and trunk, so where the trunk begins is assumed"
            )
    if not chosen:
        raise LeftOut("No trunk opening was drawn")
    cut = max(chosen, key=lambda c: abs(panels.area(c.ring)))
    return {
        "source": f"The outline of {cut.name} in the body, and how far down it was cut",
        "outline": [list(p) for p in cut.ring],
        "free_down_to_mm": cut.low,
    }


def _at(ring: list[Flat], z: float) -> list[float]:
    """Where a closed line (x, z) crosses a height."""
    return [
        x0 + (x1 - x0) * (z - z0) / (z1 - z0)
        for (x0, z0), (x1, z1) in zip(ring, ring[1:] + ring[:1], strict=True)
        if z0 != z1 and min(z0, z1) <= z <= max(z0, z1)
    ]


def _pillar(body: BodyShape, side: int) -> dict:
    doors = {s.kind: s for s in body.seams if s.kind in ("front_door", "rear_door")}
    if len(doors) < 2:
        raise LeftOut("No front and rear door were drawn as panels")
    front, rear = (panels.through(body, doors[k]) for k in ("front_door", "rear_door"))
    low = max(min(z for _, z in ring) for ring in (front, rear))
    high = min(max(z for _, z in ring) for ring in (front, rear))
    levels = {low, high} | {z for _, z in (*front, *rear) if low < z < high}
    # A level edge would give its whole length at its own height, so stay just beside it.
    levels = sorted(
        {min(max(z + d, low + 0.01), high - 0.01) for z in levels for d in (-0.01, 0.01)}
    )
    if high - low < 100:
        raise LeftOut("The two doors do not stand side by side")
    behind = [(max(_at(rear, z)), z) for z in levels]
    ahead = [(min(_at(front, z)), z) for z in levels]
    if any(a[0] - b[0] < 1 for a, b in zip(ahead, behind, strict=True)):
        raise LeftOut("The openings of the two doors leave no pillar at some height")
    ring = [*ahead[::-1], *behind]
    names = {f"opening-{s.name}" for s in doors.values()}
    dense = panels._close_set(ring)
    for cut in body.cuts:
        if cut.view == "side" and cut.name not in names:
            if any(outlines.clearance(p, cut.ring) < 0 for p in dense) or any(
                outlines.clearance(p, ring) < 0 for p in cut.ring
            ):
                raise LeftOut(f"{cut.name} was drawn into the pillar")
    skin = [y for x, z in dense if (y := outlines.side_skin(body, x, z)) is not None]
    if not skin:
        raise LeftOut("The skin beside the doors is not known")
    across = sorted((side * (min(skin) - INSIDE_MM), side * (max(skin) + 10)))
    return {
        "source": "Between the openings of the front and rear door in the body",
        "outline": [list(p) for p in ring],
        "across_mm": across,
        "parts": ["body"],
    }


def along(line: list[Flat], step: float) -> list[Flat]:
    """An open line with more points on its straight pieces."""
    found = []
    for a, b in itertools.pairwise(line):
        count = max(1, math.ceil(math.dist(a, b) / step))
        found += [
            (a[0] + (b[0] - a[0]) * i / count, a[1] + (b[1] - a[1]) * i / count)
            for i in range(count)
        ]
    return [*found, line[-1]]


def _arches(made) -> list[dict]:
    """The round walls of the wheel arches, as the recipe of the body cuts them."""
    found = []
    for step in made.recipes["body"]["steps"]:
        if step["id"].startswith("arch-") and step["profile"]["kind"] == "circle":
            x, inner, z = step["placement"]["translation_mm"]
            place = {
                "source": "The round cut for a wheel in the body, as large as the wheel needs",
                "parts": ["body"],
                "centre": [x, z],
                "radius_mm": step["profile"]["radius"],
                # The cut runs on past the skin, where the wall ends.
                "across_mm": [inner, round(inner + step["distance"], 4)],
            }
            found.append({"name": step["id"], "place": place})
    return found


def _roof_edge(made) -> dict:
    body, traced = made.body, made.body.traced
    if traced is None or not body.windshield:
        raise LeftOut("No outlines shape the roof")
    (foot, _), (head, _) = body.windshield
    cuts = [c for c in body.cuts if c.glass and c.rear < (foot + head) / 2 < c.front]
    if not cuts:
        raise LeftOut("No windshield opening was drawn in the front view")
    if len(cuts) > 1 or not min(y for y, _ in cuts[0].ring) < 0 < max(y for y, _ in cuts[0].ring):
        raise LeftOut("The windshield was drawn in two halves")
    half = outlines._upper_edge(cuts[0].ring, 0.05)
    last = half[-1][0] - END_MM
    line = [p for p in along(half, 20.0) if p[0] < last]
    guide = []
    for y, z in [*((-y, z) for y, z in reversed(line[1:])), *line]:
        rear, front = cuts[0].rear, foot
        if not traced.upper(front, abs(y)) < z < traced.upper(rear, abs(y)):
            raise LeftOut("The upper edge of the windshield does not lie on the planned skin")
        for _ in range(30):
            x = (rear + front) / 2
            rear, front = (x, front) if traced.upper(x, abs(y)) > z else (rear, x)
        guide.append([rear, y])
    if len(guide) < 2:
        raise LeftOut("The upper edge of the windshield is too short")
    return {
        "source": f"The upper edge of {cuts[0].name}, laid on the planned skin",
        "parts": ["body"],
        "guide": guide,
        "toward": [-1.0, 0.0],
        "reach_mm": REACH_MM,
    }
