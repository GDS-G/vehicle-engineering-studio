"""Typed vehicle blueprint, `ves.blueprint.v1`.

X forward, Y left, Z up, millimetres. The origin is on the ground below the front axle, on the
centre plane, so the rear axle is at x = -wheelbase. Drawings and data sheets measure from there.
This is not the project frame of ADR-002, whose origin lies midway between the axles; `placed`
converts.

Every value names its source and how it was obtained. A value may be unknown, but then it states a
reason. There is no basis for an assumed value: a generator that assumes something records it in
its own output, so an assumption can never come back later looking like blueprint data.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, ValidationError, model_validator

from ves.assembly import Contract, Coordinate, Digest, Finite, Reason, Slug
from ves.outline import ACROSS_MM, Use, View, check_line, crossing

BLUEPRINT_VERSION = "ves.blueprint.v1"
MAX_BLUEPRINT_BYTES = 4 * 1024 * 1024
SUM_TOLERANCE_MM = 1.0
FITS_MM = 10.0  # A section this close to side and top view stands at a good place.

Basis = Literal["stated", "derived", "proposed", "traced"]
Positive = Annotated[float, Field(gt=0, le=50_000, allow_inf_nan=False)]

# Sizes and heights above the ground. Positions along the vehicle are points, not dimensions.
DIMENSIONS = {
    "length": "Overall length",
    "body_width": "Largest width without mirrors, wheel-arch flares included",
    "side_width": "Largest width between the body sides, without flares",
    "height": "Overall height",
    "wheelbase": "Front to rear axle",
    "front_track": "Distance between front tyre centre planes",
    "rear_track": "Distance between rear tyre centre planes",
    "front_overhang": "Front axle to foremost body point",
    "rear_overhang": "Rear axle to rearmost body point",
    "ground_clearance": "Lowest body point",
    "tyre_diameter": "Outside diameter",
    "tyre_width": "Section width",
    "belt_height": "Lower edge of the side glass",
    "hood_front_height": "Front edge of the hood",
    "floor_height": "Cabin floor at the heel point",
    "hood_width": "Hood panel, largest; sets where the hood lines start at the nose",
    "roof_width": "Roof panel, largest",
    "roof_length": "Roof panel, front to rear",
    "rail_width": "Ladder frame rail, across",
    "rail_height": "Ladder frame rail, upright",
    "sill_bottom_height": "Unibody sill, lower face",
    "sill_top_height": "Unibody sill, upper face",
    "sill_half_width": "Centre plane to the sill's outer face",
    "tunnel_half_width": "Centre plane to the floor tunnel's side",
}

# A point may leave a coordinate unknown, for example a door edge that is given only along X.
POINTS = {
    "hood_hinge": "Rear edge of the hood",
    "windshield_base": "Lower edge of the windshield on the centre plane",
    "a_pillar_base": "Outer foot of the A-pillar",
    "a_pillar_top": "A-pillar at the roof",
    "roof_peak": "Highest point of the roof",
    "backlight_base": "Lower edge of the rear window on the centre plane",
    "rear_closure_hinge": "Hinge of the trunk lid, hatch or tailgate",
    "front_door_front": "Front edge of the front door",
    "front_door_rear": "Rear edge of the front door",
    "rear_door_rear": "Rear edge of the rear door",
    "firewall": "Bulkhead between engine bay and cabin",
    "floor_kick_up": "Where the floor starts to rise over the rear axle",
    "floor_kick_end": "Where that rise ends",
}

# Longitudinal lines on the left half of the body, bottom to top. The body generator assumes the
# ones that are missing. Tracing replaces them one by one under the same names.
FEATURE_LINES = (
    "rocker",
    "lower_crease",
    "shoulder",
    "glass_base",
    "roof_rail",
    "centre",
)


class Source(Contract):
    source_id: Slug
    kind: Literal["specification", "drawing", "tracing", "invented"]
    title: Annotated[str, Field(min_length=1, max_length=200)]
    sha256: Digest | None = None
    note: Annotated[str, Field(max_length=500)] = ""


class Sourced(Contract):
    source: Slug
    basis: Basis
    reason: Reason | None = None  # Required while something is unknown, forbidden otherwise.

    def _check_reason(self, unknown: bool):
        if unknown and self.reason is None:
            raise ValueError("An unknown value needs a reason")
        if not unknown and self.reason is not None:
            raise ValueError("A known value cannot carry a reason for being unknown")


class Dimension(Sourced):
    value: Positive | None

    @model_validator(mode="after")
    def check(self):
        self._check_reason(self.value is None)
        return self


class Point(Sourced):
    x: Coordinate | None = None
    y: Coordinate | None = None
    z: Coordinate | None = None

    @model_validator(mode="after")
    def check(self):
        self._check_reason(None in (self.x, self.y, self.z))
        return self


class Path3(Sourced):
    """Open line in space, front to rear."""

    points: Annotated[
        list[tuple[Coordinate, Coordinate, Coordinate]], Field(min_length=2, max_length=1000)
    ]

    @model_validator(mode="after")
    def check(self):
        self._check_reason(False)
        if any(a[0] <= b[0] for a, b in zip(self.points, self.points[1:], strict=False)):
            raise ValueError("Points must run from front to rear, each behind the one before")
        return self


class Tracing(Contract):
    """How well a traced line is known. A side view, for example, gives heights but no widths."""

    accuracy_mm: Positive | None = None  # None while nobody has measured it.
    width_basis: Basis | None = None  # None means the same basis as the line itself.
    height_basis: Basis | None = None


class FeatureLine(Path3, Tracing):
    crease: bool = True  # False blends the surface smoothly across the line.

    @model_validator(mode="after")
    def check_side(self):
        if any(p[1] < 0 for p in self.points):
            raise ValueError("Points must lie on the left half; the right half is mirrored")
        return self


class AccentLine(Sourced, Tracing):
    """Extra ridge or groove on the left half, in any direction and of any length.

    The points are the crest. Where they lie outside the body the line is raised, where they lie
    inside it is sunk. A line that ends on the surface fades out there.
    """

    points: Annotated[
        list[tuple[Coordinate, Coordinate, Coordinate]], Field(min_length=2, max_length=1000)
    ]
    reach: Annotated[float, Field(ge=5, le=400, allow_inf_nan=False)]  # Slope width to each side.

    @model_validator(mode="after")
    def check(self):
        self._check_reason(False)
        if any(math.dist(a, b) < 1 for a, b in zip(self.points, self.points[1:], strict=False)):
            raise ValueError("Neighbouring points must be at least 1 mm apart")
        if any(p[1] < 0 for p in self.points):
            raise ValueError("Points must lie on the left half; the right half is mirrored")
        return self


PanelKind = Literal[
    "hood", "trunk", "front_door", "rear_door", "front_bumper", "rear_bumper", "other"
]


class Tilt(Contract):
    """How far a drawing looks down (positive) or up, with one standard deviation.

    Only side views are corrected by it so far.
    """

    degrees: Annotated[float, Field(ge=-15, le=15, allow_inf_nan=False)]
    error_degrees: Annotated[float, Field(gt=0, le=15, allow_inf_nan=False)]


class Outline(Sourced, Tracing):
    """Flat curve in one view. Side is (x, z), plan is (x, y), front and rear are (y, z).

    A reference is only kept. The others shape the body:
    - silhouette in the side view: closed, on the centre plane;
    - silhouette in the plan view: half width along the vehicle, front to rear, from y = 0 up;
    - silhouette in the front or rear view: half width of the whole body from bottom to top, the
      largest over its length at each height. The front one stands above the plan view;
    - section in the front or rear view: half width from bottom to top at station x;
    - opening: closed, cuts through the body; in the plan view it opens the engine bay or trunk
      from above. It may cross the centre plane, or end on it and stand for both halves;
    - panel: an edge between panels, lies on the body and does not cut it. A closed one that names
      its `panel` is the middle of the gap around a part of its own.
    """

    view: View
    use: Use = "reference"
    drawing: Slug | None = None  # One of the blueprint's drawings.
    closed: bool
    x: Coordinate | None = None  # Station of a section.
    depth: Positive | None = (
        None  # Of an opening seen from above, below the lowest place of its rim.
    )
    # Points where the drawing has a sharp corner. None: corners are found from the bend angle.
    corners: Annotated[list[Annotated[int, Field(ge=0)]], Field(max_length=200)] | None = None
    # The project's outline that this one was taken from.
    outline_id: UUID | None = Field(default=None, exclude_if=lambda value: value is None)
    # The picture that it was traced on.
    picture_sha256: Digest | None = Field(default=None, exclude_if=lambda value: value is None)
    # Of its drawing. None: nobody has measured it, which does not mean straight.
    tilt: Tilt | None = Field(default=None, exclude_if=lambda value: value is None)
    panel: PanelKind | None = Field(default=None, exclude_if=lambda value: value is None)
    points: Annotated[list[tuple[Coordinate, Coordinate]], Field(min_length=2, max_length=5000)]

    @model_validator(mode="after")
    def check(self):
        self._check_reason(False)
        if self.panel is not None and self.use != "panel":
            raise ValueError("Only a panel line names a panel")
        # A closed panel line follows the rules of an opening.
        use = "opening" if self.use == "panel" and self.closed else self.use
        if self.depth is not None and (use, self.view) != ("opening", "plan"):
            raise ValueError("Only an opening in the plan view has a depth")
        if self.corners and max(self.corners) >= len(self.points):
            raise ValueError("A corner names a point that does not exist")
        check_line(self.view, use, self.closed, self.x, self.points)
        return self


class Drawing(Contract):
    """One view as it was traced. Sizes are measured in it, before anything is fitted."""

    view: Literal["side", "plan", "front", "rear"]
    source: Slug
    mm_per_unit: Positive  # Scale from the drawing's own units.
    length: Positive | None = None
    width: Positive | None = None
    height: Positive | None = None


class Member(Sourced):
    """Crossmember (width along X) or body mount (y is the mount centre, left side)."""

    kind: Literal["crossmember", "body_mount"]
    x: Coordinate
    y: Coordinate | None = None
    width: Positive | None = None

    @model_validator(mode="after")
    def check(self):
        needed = self.width if self.kind == "crossmember" else self.y
        self._check_reason(needed is None)
        return self


class Conflict(Contract):
    """Two sources, or two values of one source, that cannot both be right."""

    subject: Slug
    detail: Annotated[str, Field(min_length=1, max_length=500)]
    apart_mm: Finite | None = None  # How far both are apart, where that is a length.


class Blueprint(Contract):
    schema_version: Literal["ves.blueprint.v1"] = BLUEPRINT_VERSION
    purpose: Literal["synthetic_test", "preliminary_test"]
    slug: Slug
    vehicle_id: UUID | None = Field(default=None, exclude_if=lambda value: value is None)
    construction: Literal["ladder", "unibody"] | None
    body_type: Literal["three_box", "two_box", "van", "pickup"] | None
    sources: Annotated[list[Source], Field(min_length=1, max_length=32)]
    dimensions: dict[Slug, Dimension] = Field(default_factory=dict)
    points: dict[Slug, Point] = Field(default_factory=dict)
    rail_path: Path3 | None = None  # Centre line of the left ladder rail.
    members: Annotated[list[Member], Field(max_length=64)] = Field(default_factory=list)
    feature_lines: dict[Slug, FeatureLine] = Field(default_factory=dict)
    accent_lines: Annotated[dict[Slug, AccentLine], Field(max_length=24)] = Field(
        default_factory=dict
    )
    drawings: Annotated[dict[Slug, Drawing], Field(max_length=32)] = Field(default_factory=dict)
    outlines: dict[Slug, Outline] = Field(default_factory=dict)
    conflicts: Annotated[list[Conflict], Field(max_length=64)] = Field(default_factory=list)
    not_imported: Annotated[list[str], Field(max_length=256)] = Field(default_factory=list)

    @model_validator(mode="after")
    def check(self):
        ids = [s.source_id for s in self.sources]
        if len(set(ids)) != len(ids):
            raise ValueError("Duplicate source ID")
        for label, found, known in (
            ("dimension", self.dimensions, DIMENSIONS),
            ("point", self.points, POINTS),
            ("feature line", self.feature_lines, FEATURE_LINES),
        ):
            if extra := sorted(set(found) - set(known)):
                raise ValueError(f"Unknown {label}: {', '.join(extra)}")
        items = [
            *self.dimensions.values(),
            *self.points.values(),
            *self.feature_lines.values(),
            *self.accent_lines.values(),
            *self.outlines.values(),
            *self.drawings.values(),
            *self.members,
            *([self.rail_path] if self.rail_path else []),
        ]
        if missing := sorted({i.source for i in items} - set(ids)):
            raise ValueError(f"Unlisted source: {', '.join(missing)}")
        for name, line in self.outlines.items():
            if line.drawing is not None:
                drawing = self.drawings.get(line.drawing)
                if drawing is None or drawing.view != line.view:
                    raise ValueError(f"Outline {name} names no drawing of the {line.view} view")
        for view in ("side", "plan"):
            if len(self.traced("silhouette", view)) > 1:
                raise ValueError(f"There can be only one {view} silhouette")
        stations = [line.x for line in self.traced("section").values()]
        if len(set(stations)) != len(stations):
            raise ValueError("Two sections have the same station")
        # Keeps real vehicle data from being relabelled to pass a synthetic-only gate.
        invented = {s.kind == "invented" for s in self.sources}
        if invented != {self.purpose == "synthetic_test"}:
            raise ValueError(
                "synthetic_test needs invented sources only, and other purposes allow none"
            )
        return self

    def traced(self, use: str, view: str | None = None) -> dict[str, Outline]:
        return {
            name: line
            for name, line in self.outlines.items()
            if line.use == use and view in (None, line.view)
        }

    def size(self, name: str) -> float | None:
        found = self.dimensions.get(name)
        return found.value if found else None

    def coordinate(self, name: str, axis: Literal["x", "y", "z"]) -> float | None:
        found = self.points.get(name)
        return getattr(found, axis) if found else None


class PlacedBlueprint(Blueprint):
    """The same blueprint in the project frame: the axles lie half the wheelbase from its origin.

    The generators accept nothing else, so all that they make lies in the project frame.
    """


def placed(blueprint: Blueprint) -> PlacedBlueprint:
    """The only change from the blueprint's origin to the one of the project (ADR-002)."""
    if isinstance(blueprint, PlacedBlueprint):
        raise TypeError("This blueprint already lies in the project frame")
    # Without a wheelbase no part is generated.
    return _shifted(blueprint, (blueprint.size("wheelbase") or 0.0) / 2)


def _whole(line: Outline) -> Outline:
    """A left half of a panel seen from above that ends on the centre plane is a closed line."""
    ends = line.points[0], line.points[-1]
    if (
        line.closed
        or (line.use, line.view) != ("panel", "plan")
        or len(line.points) < 4
        or max(abs(p[1]) for p in ends) > ACROSS_MM
        or crossing(line.points, True) is not None
    ):
        return line
    return line.model_copy(update={"closed": True})


def _shifted(blueprint: Blueprint, ahead: float) -> PlacedBlueprint:
    def moved(line, along: bool = True):
        change = {"points": [(p[0] + ahead, *p[1:]) for p in line.points]} if along else {}
        if getattr(line, "x", None) is not None:
            change["x"] = line.x + ahead
        return line.model_copy(update=change)

    def shifted(item):
        return item if item.x is None else item.model_copy(update={"x": item.x + ahead})

    values = {name: getattr(blueprint, name) for name in Blueprint.model_fields}
    values |= {
        "points": {k: shifted(p) for k, p in blueprint.points.items()},
        "members": [shifted(m) for m in blueprint.members],
        "rail_path": blueprint.rail_path and moved(blueprint.rail_path),
        "feature_lines": {k: moved(v) for k, v in blueprint.feature_lines.items()},
        "accent_lines": {k: moved(v) for k, v in blueprint.accent_lines.items()},
        # Front and rear views show no x; only the station of a section moves.
        "outlines": {
            k: moved(_whole(v), v.view in ("side", "plan")) for k, v in blueprint.outlines.items()
        },
    }
    return PlacedBlueprint.model_construct(**values)


def drawn_sizes(blueprint: Blueprint) -> dict[str, float]:
    """Sizes of the traced silhouettes. A body made from them has these and no others."""
    found = {}
    for line in blueprint.traced("silhouette", "side").values():
        xs, zs = [p[0] for p in line.points], [p[1] for p in line.points]
        found |= {"length": max(xs) - min(xs), "height": max(zs)}
        for line in blueprint.traced("silhouette", "plan").values():
            found["body_width"] = 2 * max(p[1] for p in line.points)
    return found


def _reached(line: Outline, x: float) -> float | None:
    """The highest or widest place of a silhouette at x."""
    points = [*line.points, line.points[0]] if line.closed else line.points
    there = [
        a[1] + (b[1] - a[1]) * (x - a[0]) / (b[0] - a[0])
        for a, b in zip(points, points[1:], strict=False)
        if a[0] != b[0] and min(a[0], b[0]) <= x <= max(a[0], b[0])
    ]
    return max(there, default=None)


def better_station(blueprint: Blueprint, name: str) -> float | None:
    """Where a section is as high and wide as side and top view say, if not where it stands."""
    line = blueprint.outlines[name]
    sides = [next(iter(blueprint.traced("silhouette", v).values()), None) for v in ("side", "plan")]
    if None in sides:
        return None
    high, half = (max(p[i] for p in line.points) for i in (1, 0))

    def off(x: float) -> float:
        there = [_reached(side, x) for side in sides]
        if None in there:
            return math.inf
        return max(abs(there[0] - high), 2 * abs(there[1] - half))

    xs = [p[0] for p in sides[0].points]
    places = {x: off(x) for x in range(math.ceil(min(xs)), math.floor(max(xs)) + 1, 5)}
    least = min(places.values())
    # Where it fits badly everywhere, the lines disagree and another place does not cure that.
    if off(line.x) - least <= SUM_TOLERANCE_MM or least > FITS_MM:
        return None
    return float(
        min((x for x, v in places.items() if v <= least + 1), key=lambda x: abs(x - line.x))
    )


def _section_conflicts(blueprint: Blueprint, name: str, line: Outline) -> list[Conflict]:
    """The highest and widest place of a section against the other views at its station."""
    found = []
    for view, what, axis, share in (("side", "highest", 1, 1), ("plan", "widest", 0, 2)):
        for other in blueprint.traced("silhouette", view).values():
            there = _reached(other, line.x)
            if there is None:
                continue
            own, given = share * max(p[axis] for p in line.points), share * there
            if abs(own - given) > SUM_TOLERANCE_MM:
                # A front view stands above a plan, if somebody drew it.
                drawn = view == "plan" and line.basis != "proposed"
                used = f"the {'section' if drawn else f'{view} outline'} is used"
                full = blueprint.size("body_width") or share * max(p[1] for p in other.points)
                if drawn and own > full + SUM_TOLERANCE_MM:
                    used = f"the section is wider than the whole vehicle, so {full:.1f} mm is used"
                found.append(
                    Conflict(
                        subject=f"section-{name}-{view}",
                        detail=f"At its {what} place the section {name} says {own:.1f} mm, the "
                        f"{view} outline says {given:.1f} mm; {used}",
                        apart_mm=abs(own - given),
                    )
                )
    return found


def find_conflicts(blueprint: Blueprint) -> list[Conflict]:
    """Recorded conflicts plus the ones visible in the values themselves."""
    found = list(blueprint.conflicts)
    size = blueprint.size
    parts = [size("front_overhang"), size("wheelbase"), size("rear_overhang")]
    if size("length") and None not in parts:
        off = size("length") - math.fsum(parts)
        if abs(off) > SUM_TOLERANCE_MM:
            found.append(
                Conflict(
                    subject="length",
                    detail=f"Overall length is {off:+.1f} mm from wheelbase plus overhangs",
                    apart_mm=abs(off),
                )
            )
    head, hinge = (blueprint.coordinate(n, "x") for n in ("a_pillar_top", "rear_closure_hinge"))
    if (
        size("roof_length")
        and None not in (head, hinge)
        and blueprint.body_type
        in (
            "three_box",
            "pickup",
        )
    ):
        behind = hinge - (head - size("roof_length"))
        if behind > SUM_TOLERANCE_MM:
            found.append(
                Conflict(
                    subject="roof_length",
                    detail=f"The roof ends {behind:.1f} mm behind the rear hinge",
                    apart_mm=behind,
                )
            )
    # Views that disagree are reported and never averaged.
    drawn = drawn_sizes(blueprint)
    known = {c.subject for c in blueprint.conflicts}
    for name, dimension in (("length", "length"), ("width", "body_width"), ("height", "height")):
        if name in known:
            continue  # Already named, with both sizes.
        given = {k: getattr(d, name) for k, d in blueprint.drawings.items() if getattr(d, name)}
        if size(dimension):
            given["the blueprint"] = size(dimension)
        if dimension in drawn:
            outline = "plan" if name == "width" else "side"
            given[f"the {outline} outline"] = drawn[dimension]
        if len(given) > 1:
            low, high = min(given, key=given.get), max(given, key=given.get)
            if given[high] - given[low] > SUM_TOLERANCE_MM:
                found.append(
                    Conflict(
                        subject=f"drawing-{name}",
                        detail=f"The {name} is {given[high]:.1f} mm in {high} and "
                        f"{given[low]:.1f} mm in {low}",
                        apart_mm=given[high] - given[low],
                    )
                )
    for name, line in blueprint.traced("section").items():
        found += _section_conflicts(blueprint, name, line)
    peak = blueprint.coordinate("roof_peak", "z")
    if peak and size("height") and abs(peak - size("height")) > SUM_TOLERANCE_MM:
        found.append(
            Conflict(
                subject="height",
                detail=f"Roof peak is {peak - size('height'):+.1f} mm from the overall height",
                apart_mm=abs(peak - size("height")),
            )
        )
    floor, rail = size("floor_height"), blueprint.rail_path
    if floor and rail and size("rail_height"):
        door = blueprint.coordinate("front_door_front", "x")
        end = blueprint.coordinate("rear_door_rear", "x") or blueprint.coordinate(
            "front_door_rear", "x"
        )
        if door is not None and end is not None:
            tops = [p[2] + size("rail_height") / 2 for p in rail.points if end <= p[0] <= door]
            if tops and max(tops) > floor:
                found.append(
                    Conflict(
                        subject="floor_height",
                        detail=f"Cabin floor is {max(tops) - floor:.1f} mm below the rail top",
                        apart_mm=max(tops) - floor,
                    )
                )
    return found


def conflict_ids(conflicts: list[Conflict]) -> list[tuple[str, Conflict]]:
    """Each with a name of its own; two sources can disagree twice about one thing."""
    found, seen = [], {}
    for c in conflicts:
        seen[c.subject] = count = seen.get(c.subject, 0) + 1
        found.append((c.subject if count == 1 else f"{c.subject}-{count}", c))
    return found


class BlueprintError(ValueError):
    """The input is not a usable blueprint."""


def explain(error: ValidationError) -> str:
    issues = [f"{'.'.join(map(str, e['loc'])) or 'blueprint'}: {e['msg']}" for e in error.errors()]
    return "; ".join(issues[:5]) + (f" (and {len(issues) - 5} more)" if len(issues) > 5 else "")


def load_blueprint(path: Path) -> Blueprint:
    try:
        if path.stat().st_size > MAX_BLUEPRINT_BYTES:
            raise BlueprintError(f"{path.name} is larger than 4 MiB")
        return Blueprint.model_validate_json(path.read_bytes())
    except OSError as error:
        raise BlueprintError(f"Cannot read {path.name}: {error.strerror}") from error
    except ValidationError as error:
        raise BlueprintError(explain(error)) from error


def blueprint_text(blueprint: Blueprint) -> str:
    data = blueprint.model_dump(mode="json")
    return json.dumps(data, indent=1, ensure_ascii=False) + "\n"
