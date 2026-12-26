"""A finished build as the checks see it: its parts, and the places where a rule has to look.

Places are stated, never guessed. Coordinates are those of ADR 002: X forward, Y left, Z up, in
millimetres. Every part lies where it belongs in the vehicle.
"""

from __future__ import annotations

import itertools
import math
from pathlib import PurePosixPath
from typing import Annotated, Literal

from pydantic import Field, model_validator

from ves.assembly import Contract, Coordinate, Digest, Slug, Text, Vec3
from ves.cad.fit import FaceSelector

STEP_FILES, BREP_FILES = (".step", ".stp"), (".brep", ".brp")
Flat = tuple[Coordinate, Coordinate]
Ring = Annotated[list[Flat], Field(min_length=3, max_length=2000)]


class SubjectPart(Contract):
    name: Slug
    role: Slug  # What it is, such as `body`, `trunk-lid` or `front-door`.
    file: Annotated[str, Field(min_length=1, max_length=300)]  # STEP or BREP, in the folder.
    sha256: Digest

    @model_validator(mode="after")
    def check_file(self):
        path = PurePosixPath(self.file)
        if path.is_absolute() or ".." in path.parts or "\\" in self.file or ":" in self.file:
            raise ValueError("A part lies below the folder of the build")
        if path.suffix.lower() not in (*STEP_FILES, *BREP_FILES):
            raise ValueError("The file of a part is STEP (.step, .stp) or BREP (.brep, .brp)")
        return self


class MissingPart(Contract):
    """A part that was planned and is not in the build. No rule that needs it can be met."""

    name: Slug
    role: Slug
    reason: Text  # Such as: its solid was invalid.


class Opening(Contract):
    """An opening seen from above, such as that of the trunk: its edge as X and Y."""

    kind: Literal["opening"] = "opening"
    name: Slug
    source: Text  # Where the place comes from, for a person.
    outline: Ring
    free_down_to_mm: Coordinate  # Nothing stands in the opening above this height.


class Pillar(Contract):
    """The part of a pillar that has to be closed, seen from the side: its edge as X and Z."""

    kind: Literal["pillar"] = "pillar"
    name: Slug
    source: Text
    outline: Ring
    across_mm: Flat  # Between which Y the pillar lies, rising. It names the side of the vehicle.
    parts: Annotated[list[Slug], Field(min_length=1, max_length=32)]  # Names. Not the doors.

    @model_validator(mode="after")
    def check_range(self):
        if self.across_mm[0] >= self.across_mm[1]:
            raise ValueError("across_mm runs from the lower to the higher value")
        return self


class Seam(Contract):
    """The whole edge of a part in its opening, such as a door in the body."""

    kind: Literal["seam"] = "seam"
    name: Slug
    source: Text
    parts: Annotated[list[Slug], Field(min_length=2, max_length=32)]  # The part, then around it.
    skin: FaceSelector  # The visible skin of the first part, in the frame of the vehicle.
    depth_mm: Annotated[float, Field(ge=0.1, le=20, allow_inf_nan=False)]  # See `SeamLine`.
    corners: Annotated[int, Field(ge=0, le=64, strict=True)] = 0
    inward_bends: Annotated[int, Field(ge=0, le=64, strict=True)] = 0


class Edge(Contract):
    """An edge seen from above, such as the front edge of the roof, and a line drawn near it."""

    kind: Literal["edge"] = "edge"
    name: Slug
    source: Text
    parts: Annotated[list[Slug], Field(min_length=1, max_length=32)]
    guide: Annotated[list[Flat], Field(min_length=2, max_length=500)]  # X and Y, end to end.
    toward: Flat  # Direction from the free side of the edge to the part.
    reach_mm: Annotated[float, Field(ge=1, le=200, allow_inf_nan=False)] = 30

    @model_validator(mode="after")
    def check_direction(self):
        if math.hypot(*self.toward) < 1e-6:
            raise ValueError("toward needs a direction")
        return self


class Slope(Contract):
    """Lines seen from above, each from the foot of the windshield to the firewall."""

    kind: Literal["slope"] = "slope"
    name: Slug
    source: Text
    parts: Annotated[list[Slug], Field(min_length=1, max_length=32)]
    lines: Annotated[list[tuple[Flat, Flat]], Field(min_length=1, max_length=100)]

    @model_validator(mode="after")
    def check_lines(self):
        if any(math.dist(*line) < 1 for line in self.lines):
            raise ValueError("A line needs a length")
        return self


class Ledge(Contract):
    """The ledge around the windshield: cuts from inside the opening out across it, just above it.

    Metal that lies further below a cut than `within_mm` belongs to other panels.
    """

    kind: Literal["ledge"] = "ledge"
    name: Slug
    source: Text
    parts: Annotated[list[Slug], Field(min_length=1, max_length=32)]
    cuts: Annotated[list[tuple[Vec3, Vec3]], Field(min_length=1, max_length=500)]  # Start, way.
    down: Vec3  # From the glass onto the ledge.
    within_mm: Annotated[float, Field(ge=1, le=100, allow_inf_nan=False)] = 15

    @model_validator(mode="after")
    def check_directions(self):
        if any(math.hypot(*way) < 1e-6 for way in (self.down, *(cut[1] for cut in self.cuts))):
            raise ValueError("Each way needs a direction")
        return self


Course = Annotated[list[Vec3], Field(min_length=2, max_length=2000)]  # Points, end to end.


def check_course(points: list) -> None:
    if any(math.dist(a, b) < 0.01 for a, b in itertools.pairwise(points)):
        raise ValueError("Two points in a row lie at the same place")


class Joint(Contract):
    """Where two parts meet along a line, such as the rear body and the frame.

    A `seam` is the whole edge of one part. A joint can end, and either part can go on beyond it.
    """

    kind: Literal["joint"] = "joint"
    name: Slug
    source: Text
    parts: Annotated[list[Slug], Field(min_length=2, max_length=2)]
    points: Course  # In the middle between the parts, or where they touch.

    @model_validator(mode="after")
    def check_joint(self):
        if self.parts[0] == self.parts[1]:
            raise ValueError("A joint needs two different parts")
        check_course(self.points)
        return self


class Line(Contract):
    """A crease or a ridge on the visible side of a part."""

    kind: Literal["line"] = "line"
    name: Slug
    source: Text
    part: Slug
    form: Literal["crease", "ridge"]  # A ridge has a crest and two sides.
    points: Course  # On the skin, along the middle of the crease or the crest of the ridge.
    outward: Vec3  # Roughly out of the metal, on the side from which one sees the line.

    @model_validator(mode="after")
    def check_line(self):
        if math.hypot(*self.outward) < 1e-6:
            raise ValueError("outward needs a direction")
        check_course(self.points)
        return self


class Arch(Contract):
    """The round inner wall of a wheel arch. It belongs to the opening, not to the outer skin."""

    kind: Literal["arch"] = "arch"
    name: Slug
    source: Text
    parts: Annotated[list[Slug], Field(min_length=1, max_length=32)]
    centre: Flat  # X and Z.
    radius_mm: Annotated[float, Field(ge=50, le=700, allow_inf_nan=False)]
    across_mm: Flat  # Between which Y the wall lies, rising. It names the side of the vehicle.

    @model_validator(mode="after")
    def check_range(self):
        if self.across_mm[0] >= self.across_mm[1]:
            raise ValueError("across_mm runs from the lower to the higher value")
        return self


Place = Annotated[
    Opening | Pillar | Seam | Edge | Slope | Ledge | Joint | Line | Arch,
    Field(discriminator="kind"),
]


class LeftOut(Contract):
    """A place that the build has and that could not be stated. No rule looks there."""

    kind: Literal["opening", "pillar", "seam", "edge", "slope", "ledge", "joint", "line", "arch"]
    name: Slug
    parts: Annotated[list[Slug], Field(max_length=32)] = []  # As in the place, if known.
    reason: Text  # In words for a person who does not know the program.


class Subject(Contract):
    schema_version: Literal["ves.buildrules.subject.v1"] = "ves.buildrules.subject.v1"
    vehicle: Slug
    parts: Annotated[list[SubjectPart], Field(max_length=500)]
    # Every planned part is in one of the two lists. Left out of both, nobody would notice it.
    missing: Annotated[list[MissingPart], Field(max_length=500)] = []
    places: Annotated[list[Place], Field(max_length=200)] = []
    left_out: Annotated[list[LeftOut], Field(max_length=200)] = []

    @model_validator(mode="after")
    def check_names(self):
        planned = [*self.parts, *self.missing]
        if not planned:
            raise ValueError("A build has at least one planned part")
        places = [*self.places, *self.left_out]
        for items in (planned, places):
            names = [item.name for item in items]
            if len(set(names)) != len(names):
                raise ValueError("Each part and each place needs its own name")
        known = {part.name for part in planned}
        doors = {p.name for p in planned if p.role == "door" or p.role.endswith("-door")}
        for place in places:
            if place.kind == "pillar" and (wrong := doors & set(place.parts)):
                raise ValueError(f"{place.name} is closed without its door: {sorted(wrong)[0]}")
            own = {place.part} if isinstance(place, Line) else set(getattr(place, "parts", ()))
            if missing := own - known:
                raise ValueError(f"{place.name} names an unknown part: {sorted(missing)[0]}")
        return self
