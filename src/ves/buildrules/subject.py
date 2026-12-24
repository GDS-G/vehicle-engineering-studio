"""A finished build as the checks see it: its parts, and the places where a rule has to look.

Places are stated, never guessed. Coordinates are those of ADR 002: X forward, Y left, Z up, in
millimetres. Every part lies where it belongs in the vehicle.
"""

from __future__ import annotations

from pathlib import PurePosixPath
from typing import Annotated, Literal

from pydantic import Field, model_validator

from ves.assembly import Contract, Coordinate, Digest, Slug, Text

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


Place = Annotated[Opening | Pillar, Field(discriminator="kind")]


class Subject(Contract):
    schema_version: Literal["ves.buildrules.subject.v1"] = "ves.buildrules.subject.v1"
    vehicle: Slug
    parts: Annotated[list[SubjectPart], Field(min_length=1, max_length=500)]
    places: Annotated[list[Place], Field(max_length=200)] = []

    @model_validator(mode="after")
    def check_names(self):
        for items in (self.parts, self.places):
            names = [item.name for item in items]
            if len(set(names)) != len(names):
                raise ValueError("Each part and each place needs its own name")
        known = {part.name for part in self.parts}
        doors = {p.name for p in self.parts if p.role == "door" or p.role.endswith("-door")}
        for place in self.places:
            if place.kind == "pillar" and (wrong := doors & set(place.parts)):
                raise ValueError(f"{place.name} is closed without its door: {sorted(wrong)[0]}")
            if missing := set(getattr(place, "parts", ())) - known:
                raise ValueError(f"{place.name} names an unknown part: {sorted(missing)[0]}")
        return self
