"""What the pictures say about heights, as data for the CAD generators (ves.depth.v1)."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field, model_validator

from ves.assembly import Contract, Coordinate, Slug, Text, Unit

Name = Literal["top", "left", "right", "front", "rear"]
Side = Literal["inside", "outside"]
Size = Annotated[float, Field(gt=0, le=1_000_000, allow_inf_nan=False)]
Range = tuple[Coordinate, Coordinate]


def rising(range_: Range | None):
    if range_ is not None and range_[0] >= range_[1]:
        raise ValueError("A range runs from the lower to the higher value")


class Sizes(Contract):
    """Where the outline of the part ends along each axis, by its written sizes.

    Written sizes are fixed. Each picture is stretched to them along each of its axes. Leave out
    an axis whose size is not written; the top picture then gives X and Y.
    """

    x: Range | None = None
    y: Range | None = None
    z: Range | None = None

    @model_validator(mode="after")
    def check(self):
        for range_ in (self.x, self.y, self.z):
            rising(range_)
        return self


class Decision(Contract):
    """A height that a person or an AI adds, confirms or rejects.

    `x` and `y` are the range of the line in the top picture. `confirm` and `reject` need a found
    line and a candidate at that height. `add` may also name a place where no line was found.
    """

    action: Literal["add", "confirm", "reject"]
    x: Range
    y: Range
    side: Side = "inside"
    z_mm: Coordinate
    error_mm: Size | None = None
    source: Text  # Who decided it, and from what.

    @model_validator(mode="after")
    def check(self):
        rising(self.x)
        rising(self.y)
        if (self.error_mm is None) == (self.action == "add"):
            raise ValueError("An added height needs its error; the others keep the measured one")
        return self


class Candidate(Contract):
    view: Name
    z_mm: Coordinate
    error_mm: Size
    # Largest difference between the ends of the line in this view and in the top view.
    shared_axis_difference_mm: Annotated[float, Field(ge=0, allow_inf_nan=False)]


class Level(Contract):
    """Height of the surface just inside or just outside the line."""

    side: Side
    z_mm: Coordinate
    error_mm: Size  # One standard deviation.
    basis: Literal["matched", "confirmed", "by_hand"]
    # Against chance matches. It does not cover art that is wrong in all its views.
    confidence: Unit | None  # Null for a height from a person or an AI.
    seen_in: list[Candidate]
    source: Text | None = None


class Open(Contract):
    """A height that the pictures do not settle, with everything that would fit."""

    side: Side
    reason: Literal[
        # The pictures show different heights, or one shows nothing as high as this at the place.
        "conflict",
        "ambiguous",  # One picture shows several edges that fit.
        "shared",  # The one edge that fits also fits other lines.
        # Only one direction shows this lower edge; something in front may hide the real one.
        "covered",
        "weak",  # It fits, but so many edges were tried that chance could explain it.
    ]
    candidates: list[Candidate]


class Feature(Contract):
    """A closed line of the top picture."""

    id: Slug
    kind: Literal["outline", "hole", "by_hand"]
    x: Range
    y: Range
    error_mm: Size  # Of each end of the ranges.
    # Straight pieces (x, y), counter-clockwise, without repeating the first point: 3 to 200 points
    # at least 1 mm apart, no crossings. Empty if the line cannot be drawn that way.
    outline: list[tuple[Coordinate, Coordinate]]
    pair: Slug | None = None  # The same line on the other side of the vehicle (Y mirrored).
    # False: a piece of a flank, or a line with a gap. It is not looked for in other pictures.
    level_line: bool
    levels: list[Level]
    open: list[Open]


class Fit(Contract):
    """One axis of one picture against the written size, or against the top picture."""

    axis: Literal["x", "y", "z"]
    against: Literal["written", "top", "nothing"]
    scale: Size
    offset_mm: Coordinate
    # Largest difference at the two ends of the part before the correction.
    difference_mm: Annotated[float, Field(ge=0, allow_inf_nan=False)] | None


class Picture(Contract):
    view: Name
    mm_per_pixel: Size
    fits: list[Fit]
    used: bool
    reason: Text


class DepthPoints(Contract):
    """Project frame of ADR-002, millimetres. Everything not listed as a level is unknown."""

    format: Literal["ves.depth.v1"] = "ves.depth.v1"
    sizes: Sizes
    agreement_mm: Annotated[float, Field(ge=0, allow_inf_nan=False)]
    pictures: list[Picture]
    features: list[Feature]
