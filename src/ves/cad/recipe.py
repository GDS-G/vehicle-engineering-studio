"""Typed, bounded CAD recipes. Data only: no expressions, code, file paths or commands.

Units and frame follow ADR-002: millimetres, radians, right-handed X forward, Y left, Z up.
Profiles are drawn in the local XY plane of their placement. Placements use the assembly
Transform convention, so no second rotation convention exists in VES.
"""

from __future__ import annotations

import hashlib
import json
import math
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, StrictBool, StrictInt, model_serializer, model_validator

from ves.assembly import Contract, Finite, ParameterText, Revision, Slug, Socket, Transform

RECIPE_VERSION = "ves.cad.recipe.v1"
MAX_COORDINATE_MM = 50_000.0
MIN_LENGTH_MM = 0.01
MAX_STEPS = 128
MAX_POINTS = 256  # Per profile or path.
MAX_TOTAL_POINTS = 4096
MAX_SECTIONS = 32
MAX_TOOLS = 64
MAX_COPIES = 64
MAX_RECIPE_BYTES = 1024 * 1024  # Input files only.
MAX_PROVENANCE = 1900  # The part contract allows 2,000 and adds the digest and PRELIMINARY_LABEL.

StepId = Annotated[str, Field(pattern=r"^[a-z0-9]+(?:[-_][a-z0-9]+)*$", max_length=64)]
Position = Annotated[float, Field(ge=-MAX_COORDINATE_MM, le=MAX_COORDINATE_MM, allow_inf_nan=False)]
Length = Annotated[float, Field(ge=MIN_LENGTH_MM, le=MAX_COORDINATE_MM, allow_inf_nan=False)]
Point2 = tuple[Position, Position]
Point3 = tuple[Position, Position, Position]
Direction = tuple[Finite, Finite, Finite]


def _check_unit(vector: Direction, label: str):
    if not math.isclose(math.hypot(*vector), 1.0, abs_tol=1e-6):
        raise ValueError(f"{label} must be a unit vector")


def _check_spacing(points, label: str):
    for index, (a, b) in enumerate(zip(points, points[1:], strict=False)):
        if math.dist(a, b) < MIN_LENGTH_MM:
            raise ValueError(f"{label} points {index} and {index + 1} are closer than 0.01 mm")


def _cross(o, a, b) -> float:
    return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])


def _segments_touch(a, b, c, d) -> bool:
    def on(p, q, r):
        return min(p[0], q[0]) <= r[0] <= max(p[0], q[0]) and min(p[1], q[1]) <= r[1] <= max(
            p[1], q[1]
        )

    d1, d2, d3, d4 = _cross(c, d, a), _cross(c, d, b), _cross(a, b, c), _cross(a, b, d)
    if ((d1 > 0) != (d2 > 0)) and ((d3 > 0) != (d4 > 0)) and 0 not in (d1, d2, d3, d4):
        return True
    return (
        (d1 == 0 and on(c, d, a))
        or (d2 == 0 and on(c, d, b))
        or (d3 == 0 and on(a, b, c))
        or (d4 == 0 and on(a, b, d))
    )


class Rectangle(Contract):
    kind: Literal["rectangle"]
    width: Length
    height: Length
    center: Point2 = (0.0, 0.0)


class Circle(Contract):
    kind: Literal["circle"]
    radius: Length
    center: Point2 = (0.0, 0.0)


class Ellipse(Contract):
    kind: Literal["ellipse"]
    x_radius: Length
    y_radius: Length
    center: Point2 = (0.0, 0.0)


class Polygon(Contract):
    """Closed automatically from the last point to the first."""

    kind: Literal["polygon"]
    points: Annotated[list[Point2], Field(min_length=3, max_length=MAX_POINTS)]

    @model_validator(mode="after")
    def check_shape(self):
        ring = [*self.points, self.points[0]]
        _check_spacing(ring, "Polygon")
        area = sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(ring, ring[1:], strict=False)) / 2
        if abs(area) < MIN_LENGTH_MM**2:
            raise ValueError("Polygon encloses no area")
        count = len(self.points)
        for i in range(count):
            for j in range(i + 2, count):
                if i == 0 and j == count - 1:
                    continue
                if _segments_touch(ring[i], ring[i + 1], ring[j], ring[j + 1]):
                    raise ValueError(f"Polygon edges {i} and {j} cross or touch")
        return self


class ClosedSpline(Contract):
    """One smooth closed curve through all the points, with no joint. Do not repeat the first."""

    kind: Literal["closed_spline"]
    points: Annotated[list[Point2], Field(min_length=4, max_length=MAX_POINTS)]

    @model_validator(mode="after")
    def check_points(self):
        _check_spacing([*self.points, self.points[0]], "Closed spline")
        return self


class LineTo(Contract):
    kind: Literal["line"]
    to: Point2


class ArcTo(Contract):
    kind: Literal["arc"]
    through: Point2
    to: Point2


class SplineTo(Contract):
    """Interpolating curve through each point in order, ending at `to`."""

    kind: Literal["spline"]
    through: Annotated[list[Point2], Field(min_length=1, max_length=MAX_POINTS)]
    to: Point2


class Corner(Contract):
    """Rounds the corner between the segment before and the one after it. Only in loft sections."""

    kind: Literal["corner"]
    radius: Length


class CurveProfile(Contract):
    """Open chain of segments that must return exactly to `start`."""

    kind: Literal["curve"]
    start: Point2
    segments: Annotated[
        list[Annotated[LineTo | ArcTo | SplineTo | Corner, Field(discriminator="kind")]],
        Field(min_length=2, max_length=MAX_POINTS),
    ]

    @model_validator(mode="after")
    def check_chain(self):
        current = self.start
        corners = [s.kind == "corner" for s in self.segments]
        if (
            corners[0]
            or corners[-1]
            or any(a and b for a, b in zip(corners, corners[1:], strict=False))
        ):
            raise ValueError("A corner needs a drawn segment before and after it")
        for index, segment in enumerate(self.segments):
            if segment.kind == "corner":
                continue
            points = [current, segment.to]
            if segment.kind == "arc":
                points = [current, segment.through, segment.to]
                if abs(_cross(*points)) < MIN_LENGTH_MM**2:
                    raise ValueError(f"Arc segment {index} has three points on one line")
            elif segment.kind == "spline":
                points = [current, *segment.through, segment.to]
            _check_spacing(points, f"Segment {index}")
            current = segment.to
        if current != self.start:
            raise ValueError("Curve profile must end exactly at its start point")
        return self


Profile = Annotated[
    Rectangle | Circle | Ellipse | Polygon | ClosedSpline | CurveProfile,
    Field(discriminator="kind"),
]


class Axis(Contract):
    origin: Point3 = (0.0, 0.0, 0.0)
    direction: Direction

    @model_validator(mode="after")
    def check_axis(self):
        _check_unit(self.direction, "Axis direction")
        return self


class Extrude(Contract):
    """Extrude along the placement's local +Z."""

    op: Literal["extrude"]
    id: StepId
    profile: Profile
    placement: Transform = Transform()
    distance: Length


class Revolve(Contract):
    """The axis is in the part frame, must lie in the profile plane and must not cross it."""

    op: Literal["revolve"]
    id: StepId
    profile: Profile
    placement: Transform = Transform()
    axis: Axis
    angle_rad: Annotated[float, Field(gt=1e-3, le=2 * math.pi, allow_inf_nan=False)] = 2 * math.pi


class Section(Contract):
    profile: Profile
    placement: Transform


def _signature(profile: Profile):
    if profile.kind == "polygon":
        return "polygon", len(profile.points)
    if profile.kind == "curve":
        return "curve", *(s.kind for s in profile.segments)
    return (profile.kind,)


def has_corner(profile: Profile) -> bool:
    return profile.kind == "curve" and any(s.kind == "corner" for s in profile.segments)


class Loft(Contract):
    op: Literal["loft"]
    id: StepId
    sections: Annotated[list[Section], Field(min_length=2, max_length=MAX_SECTIONS)]
    ruled: StrictBool = False

    @model_validator(mode="after")
    def check_sections(self):
        if len({_signature(s.profile) for s in self.sections}) != 1:
            raise ValueError("Loft sections must share one profile kind and segment layout")
        if self.ruled and has_corner(self.sections[0].profile):
            raise ValueError("A corner needs a smooth loft, not a ruled one")
        return self


class Path3(Contract):
    kind: Literal["polyline", "spline"]
    points: Annotated[list[Point3], Field(min_length=2, max_length=MAX_POINTS)]

    @model_validator(mode="after")
    def check_points(self):
        _check_spacing(self.points, "Path")
        if self.points[0] == self.points[-1]:
            raise ValueError("Closed sweep paths are not supported")
        return self


class Sweep(Contract):
    """The profile origin sits on the path start, facing along it. x_axis fixes its roll."""

    op: Literal["sweep"]
    id: StepId
    profile: Profile
    path: Path3
    x_axis: Direction

    @model_validator(mode="after")
    def check_roll(self):
        _check_unit(self.x_axis, "x_axis")
        return self


class Boolean(Contract):
    op: Literal["union", "cut", "intersect"]
    id: StepId
    target: StepId
    tools: Annotated[list[StepId], Field(min_length=1, max_length=MAX_TOOLS)]


class EdgeSelector(Contract):
    """Edges lying wholly inside a part-frame box. Kernel edge indices are never used.

    expected_count makes a changed topology fail instead of silently selecting other edges.
    on names one or two earlier steps: an edge then counts only if it runs along the skin of each.
    """

    minimum_mm: Point3
    maximum_mm: Point3
    curve: Literal["any", "line", "circle"] = "any"
    expected_count: Annotated[int, Field(ge=1, le=512, strict=True)]
    on: Annotated[list[StepId], Field(min_length=1, max_length=2)] | None = None

    @model_validator(mode="after")
    def check_order(self):
        if self.on and len(set(self.on)) != len(self.on):
            raise ValueError("Edge region names the same step twice")
        if any(a > b for a, b in zip(self.minimum_mm, self.maximum_mm, strict=True)):
            raise ValueError("Edge region minimum cannot exceed maximum")
        return self

    @model_serializer(mode="wrap")
    def leave_out_unused(self, handler):
        """on came later. Without it a recipe is written, and digested, as it was before."""
        content = handler(self)
        if self.on is None:
            content.pop("on", None)
        return content


class EdgeTreatment(Contract):
    """size is the fillet radius or the equal chamfer setback."""

    op: Literal["fillet", "chamfer"]
    id: StepId
    target: StepId
    edges: EdgeSelector
    size: Length


class Recess(Contract):
    """Press an outline into the skin. The floor is the skin itself, moved straight in by depth.

    The placement's local +Z points into the part. The outline has its stated size in the
    placement's plane; walls that lean make the recess narrower further in.

    Islands are outlines inside it, in the same plane, where the skin stays as it is. Their walls
    and rounds are like those of the recess, so an island gets wider further in.
    """

    op: Literal["recess"]
    id: StepId
    target: StepId
    profile: Profile
    islands: list[Profile] = Field(default_factory=list, max_length=16)
    placement: Transform = Transform()
    depth: Length
    wall_angle_rad: Annotated[float, Field(ge=0.35, le=math.pi / 2, allow_inf_nan=False)] = (
        math.pi / 2
    )
    rim_radius: Length | None = None
    foot_radius: Length | None = None


class OpenLine(Contract):
    """An open chain of lines, arcs and splines in the placement's XY plane."""

    start: Point2
    segments: Annotated[
        list[Annotated[LineTo | ArcTo | SplineTo, Field(discriminator="kind")]],
        Field(min_length=1, max_length=64),
    ]

    @model_validator(mode="after")
    def check_points(self):
        points = [self.start]
        for segment in self.segments:
            points += [*_through(segment), segment.to]
        _check_spacing(points, "Line")
        return self


def _through(segment) -> list[Point2]:
    if segment.kind == "line":
        return []
    return [segment.through] if segment.kind == "arc" else segment.through


class Bead(Contract):
    """A ridge or groove of even width along a smooth line on the skin, with round ends.

    The placement's local +Z points into the part, and the line is seen along it. The top is the
    skin itself, moved straight out or in by height. The width is measured at the skin.
    wall_angle_rad is the angle between a wall and the placement's plane.
    """

    op: Literal["bead"]
    id: StepId
    target: StepId
    line: OpenLine
    placement: Transform = Transform()
    direction: Literal["out", "in"]
    width: Length
    height: Length
    wall_angle_rad: Annotated[float, Field(ge=0.35, le=math.pi / 2, allow_inf_nan=False)]
    top_radius: Length | None = None
    skin_radius: Length | None = None


class CreaseLine(Contract):
    """A hollow along a smooth line on the skin, steep beside the line and flat beyond.

    The placement's local +Z points into the part, and the line is seen along it; side is the side
    of the line, on the way from its start to its end, where the hollow lies. The depth counts from
    the skin at each place, straight in, so the hollow keeps the skin's shape. It is deepest
    at steep_width from the line and ends run_out_width further on. Over fade_length at each end
    the depth and both widths shrink together to almost nothing.
    """

    op: Literal["crease_line"]
    id: StepId
    target: StepId
    line: OpenLine
    placement: Transform = Transform()
    side: Literal["left", "right"]
    depth: Length
    steep_width: Length
    run_out_width: Length
    fade_length: Length
    bottom_radius: Length | None = None


class _Pressing(Contract):
    """Depth above zero goes towards local +Z. Half of the ramp lies on each side of the border."""

    depth: Position
    ramp: Length

    @model_validator(mode="after")
    def check_depth(self):
        if abs(self.depth) < MIN_LENGTH_MM:
            raise ValueError("The depth of a pressing must not be zero")
        return self


class RibPressing(_Pressing):
    kind: Literal["rib"]
    line: OpenLine
    width: Length


class PanelPressing(_Pressing):
    kind: Literal["panel"]
    profile: Profile


class RingPressing(_Pressing):
    kind: Literal["ring"]
    center: Point2 = (0.0, 0.0)
    radius: Length
    width: Length


Pressing = Annotated[RibPressing | PanelPressing | RingPressing, Field(discriminator="kind")]


class Sheet(Contract):
    """A pressed sheet of even thickness, drawn as a height above the placement's XY plane.

    The height is that of along at the place's X plus that of across at its Y, both flat if left
    out, each drawn as a line of (X or Y, height). The pressings then follow in their order. Each
    one replaces the depth of the earlier ones inside its border and blends into it over its ramp,
    whose width is seen from above. Widths and borders are where half the depth is reached.

    The heights are those of one side of the sheet; the thickness goes below it, or above it.
    Outline and holes are cut along local Z.
    """

    op: Literal["sheet"]
    id: StepId
    placement: Transform = Transform()
    outline: Profile
    holes: list[Profile] = Field(default_factory=list, max_length=64)
    along: OpenLine | None = None
    across: OpenLine | None = None
    pressings: list[Pressing] = Field(default_factory=list, max_length=64)
    thickness: Length
    thickness_side: Literal["below", "above"] = "below"


class Place(Contract):
    op: Literal["place"]
    id: StepId
    target: StepId
    transform: Transform


class PolarArray(Contract):
    """Evenly spaced copies over a full turn, joined into one step. Copy 0 is the target."""

    op: Literal["polar_array"]
    id: StepId
    target: StepId
    axis: Axis
    count: Annotated[int, Field(ge=2, le=MAX_COPIES, strict=True)]


Step = Annotated[
    Extrude
    | Revolve
    | Loft
    | Sweep
    | Boolean
    | EdgeTreatment
    | Recess
    | Bead
    | CreaseLine
    | Sheet
    | Place
    | PolarArray,
    Field(discriminator="op"),
]


def inputs(step: Step) -> list[str]:
    if step.op in ("union", "cut", "intersect"):
        return [step.target, *step.tools]
    return [step.target] if hasattr(step, "target") else []


def _points(profile: Profile) -> int:
    if profile.kind in ("polygon", "closed_spline"):
        return len(profile.points)
    if profile.kind == "curve":
        return sum(len(getattr(s, "through", ())) + 1 for s in profile.segments)
    return 1


Purpose = Literal["synthetic_test", "preliminary_test"]


class Recipe(Contract):
    """One part. The last step is the result.

    synthetic_test means invented values. preliminary_test means values from drawings that are not
    final, for local tests only. Approved vehicle geometry has no purpose here until the owner
    approves source references; that gate must be added deliberately with its evidence.
    parameters record what a generator was given. They do not drive the steps.
    """

    schema_version: Literal["ves.cad.recipe.v1"] = RECIPE_VERSION
    purpose: Purpose
    part_id: UUID
    revision: Revision = 1
    slug: Slug
    family: Slug
    provenance: Annotated[str, Field(min_length=1, max_length=MAX_PROVENANCE)]
    parameters: Annotated[
        dict[Slug, StrictBool | StrictInt | Finite | ParameterText], Field(max_length=256)
    ] = Field(default_factory=dict)
    steps: Annotated[list[Step], Field(min_length=1, max_length=MAX_STEPS)]
    expected_solids: Annotated[int, Field(ge=1, le=64, strict=True)] = 1
    sockets: Annotated[list[Socket], Field(max_length=256)] = Field(default_factory=list)

    @model_validator(mode="after")
    def check_graph(self):
        known, used, points = set(), set(), 0
        for step in self.steps:
            if step.id in known:
                raise ValueError(f"Duplicate step ID: {step.id}")
            references = inputs(step)
            if len(set(references)) != len(references):
                raise ValueError(f"Step {step.id} uses the same input twice")
            for name in references:
                if name not in known:
                    raise ValueError(f"Step {step.id} uses {name}, which is not an earlier step")
            for name in (step.edges.on or ()) if hasattr(step, "edges") else ():
                if name not in known:
                    raise ValueError(f"Step {step.id} looks for edges on {name}, no earlier step")
            known.add(step.id)
            used.update(references)
            if step.op == "loft":
                points += sum(_points(s.profile) for s in step.sections)
            elif step.op == "sheet":
                panels = [p.profile for p in step.pressings if p.kind == "panel"]
                for profile in (step.outline, *step.holes, *panels):
                    if has_corner(profile):
                        raise ValueError(
                            f"Step {step.id}: a corner can only be used in a loft section"
                        )
                    points += _points(profile)
            elif hasattr(step, "profile"):
                for profile in (step.profile, *getattr(step, "islands", ())):
                    if has_corner(profile):
                        raise ValueError(
                            f"Step {step.id}: a corner can only be used in a loft section"
                        )
                    points += _points(profile)
                points += len(step.path.points) if step.op == "sweep" else 0
        unused = [s.id for s in self.steps[:-1] if s.id not in used]
        if unused:
            raise ValueError(f"Steps never reach the result: {unused}")
        if points > MAX_TOTAL_POINTS:
            raise ValueError(f"Recipe has {points} points; the limit is {MAX_TOTAL_POINTS}")
        for field in ("socket_id", "name"):
            if len({getattr(s, field) for s in self.sockets}) != len(self.sockets):
                raise ValueError(f"Duplicate socket {field}")
        return self


def recipe_digest(recipe: Recipe) -> str:
    """Digest of the validated content, independent of source formatting and key order."""
    text = json.dumps(recipe.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()
