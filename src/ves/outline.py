"""Outlines traced on a drawing by a person, and the smooth line between their points.

Project frame (ADR-002): X forward, Y left, Z up, millimetres, origin on the ground midway between
the axles. Other programs copy `curve`; fixtures/generators/invented-curves.json holds its results.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, StrictBool, StrictInt, model_validator

from ves.assembly import Contract, Coordinate, Digest, Slug, Text

Flat = tuple[float, float]
View = Literal["side", "plan", "front", "rear"]
Use = Literal["reference", "silhouette", "section", "opening", "panel"]
Panel = Literal["hood", "trunk", "front_door", "rear_door", "front_bumper", "rear_bumper", "other"]
# Studio views in which each outline can be traced.
DRAWN = {
    "side": ("left", "right"),
    "plan": ("top", "under"),
    "front": ("front",),
    "rear": ("rear",),
}
PARTS = 8  # Pieces of the smooth line between two neighbouring points.
APART_MM = 0.01
BULGE_MM = 100.0  # A smooth plan line may leave the range of its two points this far; it is cut.
ACROSS_MM = 10.0  # The smooth line of a left half may cross the centre plane this far.


def hermite(x, x0, x1, y0, y1, m0, m1) -> tuple[float, float]:
    """Value and slope at x of the cubic between two places with given slopes."""
    h = x1 - x0
    t = (x - x0) / h
    value = (
        (1 + 2 * t) * (1 - t) ** 2 * y0
        + t * (1 - t) ** 2 * h * m0
        + t * t * (3 - 2 * t) * y1
        + t * t * (t - 1) * h * m1
    )
    slope = 6 * t * (t - 1) * (y0 - y1) / h + (1 - t) * (1 - 3 * t) * m0 + t * (3 * t - 2) * m1
    return value, slope


def chords(points: Sequence[Flat], parts: int = PARTS) -> list[Flat]:
    """Close-set points on a smooth plane curve through the given points."""
    if len(points) < 3:
        return list(points)
    at = [0.0]
    for a, b in zip(points, points[1:], strict=False):
        at.append(at[-1] + math.dist(a, b))
    columns = []
    for i in range(2):
        v = [p[i] for p in points]
        rise = [(v[k + 1] - v[k]) / (at[k + 1] - at[k]) for k in range(len(v) - 1)]
        slopes = [0.0] * len(v)
        for k in range(1, len(v) - 1):
            h0, h1 = at[k] - at[k - 1], at[k + 1] - at[k]
            slopes[k] = (rise[k - 1] * h1 + rise[k] * h0) / (h0 + h1)
        slopes[0], slopes[-1] = 2 * rise[0] - slopes[1], 2 * rise[-1] - slopes[-2]
        column = []
        for k in range(len(v) - 1):
            for part in range(parts):
                x = at[k] + (at[k + 1] - at[k]) * part / parts
                column.append(
                    hermite(x, at[k], at[k + 1], v[k], v[k + 1], slopes[k], slopes[k + 1])[0]
                )
        columns.append([*column, v[-1]])
    return list(zip(*columns, strict=True))


def curve(
    points: Sequence[Flat], closed: bool, corners: Sequence[int] = (), parts: int = PARTS
) -> list[Flat]:
    """The line through a person's points: smooth, with a break at each corner.

    Point i of the input is point i * parts of the result. A closed line ends where it began. Two
    corners next to each other are joined by a straight piece.
    """
    ring, count = [tuple(p) for p in points], len(points)
    if closed and not corners:
        # Two neighbours at each end leave no kink at the start.
        wrapped = [ring[(i - 2) % count] for i in range(count + 5)]
        return chords(wrapped, parts)[2 * parts : (2 + count) * parts + 1]
    marks = sorted({i % count for i in corners})
    if closed:
        breaks = [*marks, marks[0] + count]
    else:
        breaks = sorted({0, *marks, count - 1})
    line: list[Flat] = []
    for a, b in zip(breaks, breaks[1:], strict=False):
        run = [ring[i % count] for i in range(a, b + 1)]
        if len(run) == 2:
            (x0, y0), (x1, y1) = run
            shares = [i / parts for i in range(parts)]
            line += [(x0 + (x1 - x0) * s, y0 + (y1 - y0) * s) for s in shares]
        else:
            line += chords(run, parts)[:-1]
    if closed:
        start = (count - breaks[0]) * parts % len(line)
        line = line[start:] + line[:start]
    return [*line, line[0] if closed else ring[-1]]


def half_widths(points: Sequence[Flat], corners: Sequence[int] = ()) -> list[Flat]:
    """The smooth line of a plan silhouette, cut so that each x has one half width.

    A round nose bulges a little past its first point although every point lies behind the one
    before. Only what lies between the x of two neighbouring points is kept.
    """
    line, kept = curve(points, False, corners), [tuple(points[0])]
    for i, (a, b) in enumerate(zip(points, points[1:], strict=False)):
        for x, y in line[i * PARTS + 1 : (i + 1) * PARTS]:
            if max(x - a[0], b[0] - x) > BULGE_MM:
                raise ValueError(
                    f"The smooth line leaves its points near ({x:.0f}, {y:.0f}) by more than "
                    f"{BULGE_MM:.0f} mm; add a point there or mark a corner"
                )
            if b[0] < x < kept[-1][0]:
                kept.append((x, max(y, 0.0)))
        kept.append(tuple(b))
    return kept


def crossing(points: Sequence[Flat], closed: bool) -> Flat | None:
    """Where a line of straight pieces first crosses or touches itself."""
    ends = [*points, points[0]] if closed and points[0] != points[-1] else list(points)
    edges = list(zip(ends, ends[1:], strict=False))
    boxes = [(min(a[0], b[0]), max(a[0], b[0]), min(a[1], b[1]), max(a[1], b[1])) for a, b in edges]

    def turn(a, b, c):
        return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])

    # Only pieces that meet along the longer side of the line are compared.
    sizes = [max(p[k] for p in ends) - min(p[k] for p in ends) for k in (0, 1)]
    if sizes[1] > sizes[0]:
        boxes = [(*box[2:], *box[:2]) for box in boxes]
    order = sorted(range(len(edges)), key=lambda i: boxes[i][0])
    active = []
    for i in order:
        low, high, bottom, top = boxes[i]
        active = [j for j in active if boxes[j][1] >= low]
        for j in active:
            if boxes[j][2] > top or boxes[j][3] < bottom:
                continue
            if abs(i - j) == 1 or (closed and abs(i - j) == len(edges) - 1):
                continue
            (a, b), (c, d) = edges[i], edges[j]
            if turn(a, b, c) * turn(a, b, d) <= 0 and turn(c, d, a) * turn(c, d, b) <= 0:
                return a
        active.append(i)
    return None


def check_line(
    view: View,
    use: Use,
    closed: bool,
    x: float | None,
    points: Sequence[Flat],
    corners: Sequence[int] | None = None,
):
    """Rules for every outline. Without `corners` the pieces between the points are straight."""
    if (x is not None) != (use == "section"):
        raise ValueError("A section needs its station x, and nothing else has one")
    if use == "reference":
        return
    if use != "panel" and closed != (use == "opening" or (use, view) == ("silhouette", "side")):
        raise ValueError(
            "An opening and a side silhouette are closed, a panel line may be, "
            "and other lines in use are open"
        )
    views = {"silhouette": ("side", "plan", "front", "rear"), "section": ("front", "rear")}
    if view not in views.get(use, (view,)):
        raise ValueError(f"A {use} cannot come from the {view} view")
    across = {"side": None, "plan": 1}.get(view, 0)  # Which coordinate is the half width.
    half = view != "side" and use != "opening"
    if half and min(p[across] for p in points) < 0:
        raise ValueError("Points must lie on the left half; the right half is mirrored")
    if closed and len(points) < 3:
        raise ValueError("A closed line needs at least three points")
    if any(math.dist(a, b) < APART_MM for a, b in zip(points, points[1:], strict=False)):
        raise ValueError("Neighbouring points of a line in use must differ")
    if (use, view) == ("silhouette", "plan"):
        for a, b in zip(points, points[1:], strict=False):
            if a[0] <= b[0]:
                raise ValueError(
                    "A plan silhouette runs rearward with one half width at each x; "
                    f"it turns back near ({a[0]:.0f}, {a[1]:.0f})"
                )
    upward = use == "section" or use == "silhouette" and view in ("front", "rear")
    if upward and points[0][1] >= points[-1][1]:
        raise ValueError(f"A {use} from the {view} view runs from bottom to top")
    line = points
    if corners is not None:
        line = curve(points, closed, corners)
        if half and (low := min(p[across] for p in line)) < -ACROSS_MM:
            raise ValueError(
                f"The smooth line reaches {-low:.0f} mm across the centre plane; "
                "add a point there or mark a corner"
            )
        if (use, view) == ("silhouette", "plan"):
            line = half_widths(points, corners)
    if at := crossing(line, closed):
        raise ValueError(f"The line crosses itself near ({at[0]:.0f}, {at[1]:.0f})")


Pixels = Annotated[StrictInt, Field(ge=1, le=1_000_000)]


class OutlineDrawing(Contract):
    """Where the drawing lay while the outline was traced. The picture itself is not stored."""

    sha256: Digest
    view: Literal["front", "rear", "left", "right", "top", "under"]
    mm_per_pixel: Annotated[float, Field(gt=0, le=1000, allow_inf_nan=False)]
    # Middle of the picture, in millimetres to the right and up as seen in that view.
    position_mm: tuple[Coordinate, Coordinate]
    quarter_turns: Annotated[StrictInt, Field(ge=0, le=3)] = 0  # To the left.
    # Schema 1.6. Left out when null, which means not known and never zero.
    # Width and height of the decoded picture, upright by its orientation mark, before the turns.
    size_px: tuple[Pixels, Pixels] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    # How far the drawing looks down (above zero) or up, and how far off that may be.
    tilt_degrees: Annotated[float, Field(ge=-15, le=15, allow_inf_nan=False)] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    tilt_error_degrees: Annotated[float, Field(ge=0, le=15, allow_inf_nan=False)] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

    @model_validator(mode="after")
    def check_tilt(self):
        if self.tilt_error_degrees is not None and self.tilt_degrees is None:
            raise ValueError("tilt_error_degrees needs tilt_degrees")
        return self


class Outline(Contract):
    """Flat line in one view. Side is (x, z), plan is (x, y), front and rear are (y, z).

    - reference: only kept;
    - silhouette in the side view: closed, on the centre plane;
    - silhouette in the plan view: half width along the vehicle, front to rear, y from 0 up;
    - silhouette in the front or rear view: half width from bottom to top, y from 0 up;
    - section in the front or rear view: half width from bottom to top at station x;
    - opening: closed, cuts through the body;
    - panel: an edge between panels, lies on the body and does not cut it. `panel` names the part
      it belongs to; without a name it counts as other. It is open or closed. In the plan, front
      and rear view it is the left half, and what ends on the centre plane goes on mirrored.

    `curve` gives the line between the points, and `half_widths` the one of a plan silhouette. A
    closed line does not repeat its first point. A smooth line may reach a few millimetres across
    the centre plane; whoever builds from it cuts it there.
    """

    outline_id: UUID
    slug: Slug
    view: View
    use: Use = "reference"
    closed: StrictBool
    x: Coordinate | None = None  # Station of a section.
    points: Annotated[list[tuple[Coordinate, Coordinate]], Field(min_length=2, max_length=500)]
    # Points with a sharp corner, in order. An empty list says that there is none.
    corners: Annotated[list[Annotated[StrictInt, Field(ge=0)]], Field(max_length=200)]
    accuracy_mm: Annotated[float, Field(gt=0, le=1000, allow_inf_nan=False)] | None = None
    provenance: Text
    drawing: OutlineDrawing | None = None
    # Schema 1.6. Left out when null, so older projects keep their exact content.
    panel: Panel | None = Field(default=None, exclude_if=lambda value: value is None)

    def version(self, ends: bool = True) -> Literal["1.3", "1.6"]:
        """The first schema version that can hold this outline.

        Without `ends` a front or rear silhouette does not count: older builds saved it as 1.3.
        """
        drawing = self.drawing
        new = (
            self.panel is not None
            or (self.use == "panel" and self.closed)
            or (ends and self.use == "silhouette" and self.view in ("front", "rear"))
            or (drawing and (drawing.size_px, drawing.tilt_degrees) != (None, None))
        )
        return "1.6" if new else "1.3"

    @model_validator(mode="after")
    def check_outline(self):
        if any(a >= b for a, b in zip(self.corners, self.corners[1:], strict=False)):
            raise ValueError("Corners must be listed once each, in rising order")
        if self.panel is not None and self.use != "panel":
            raise ValueError("Only an outline used as panel can name a panel")
        if self.corners and self.corners[-1] >= len(self.points):
            raise ValueError("A corner names a point that does not exist")
        ends = [*self.points, self.points[0]] if self.closed else self.points
        if any(math.dist(a, b) < APART_MM for a, b in zip(ends, ends[1:], strict=False)):
            raise ValueError("Neighbouring points must differ, and a closed line has no end point")
        if self.closed and len(self.points) < 3:
            raise ValueError("A closed line needs at least three points")
        if self.drawing and self.drawing.view not in DRAWN[self.view]:
            raise ValueError(f"A {self.view} outline cannot lie on a {self.drawing.view} drawing")
        check_line(self.view, self.use, self.closed, self.x, self.points, self.corners)
        return self
