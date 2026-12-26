"""Plain-data results of a CAD run. Safe to import without the CAD kernel."""

from __future__ import annotations

import math
from collections.abc import Sequence
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field

from ves.assembly import Bounds, Contract, Digest, Finite, PartDefinition, SourceArtifact, Vec3
from ves.cad.recipe import RECIPE_VERSION, Purpose, Recipe, recipe_digest

PRELIMINARY_LABEL = "PRELIMINARY TEST. "
REPORT_VERSION = "ves.cad.report.v1"
# Largest accepted change between the solid in memory and the file read back from disk.
TOLERANCES = {
    "volume_relative": 1e-6,
    "area_relative": 1e-6,
    "centroid_mm": 1e-4,
    "bounds_mm": 1e-4,
}

Positive = Annotated[float, Field(gt=0, allow_inf_nan=False)]
NonNegative = Annotated[float, Field(ge=0, allow_inf_nan=False)]
Count = Annotated[int, Field(ge=1, strict=True)]


class CadError(Exception):
    """One failure type for the whole layer. evidence is a preserved folder, when one exists.

    crossings are the first pairs of faces, edges or corners that a self_intersection names: for
    each of the two its box as (lowest corner, highest corner) in mm, on the part as it was built.
    """

    def __init__(
        self,
        code: str,
        message: str,
        step_id: str | None = None,
        evidence: Path | None = None,
        crossings: Sequence = (),
    ):
        self.code, self.message, self.step_id, self.evidence = code, message, step_id, evidence
        self.crossings = [
            tuple((tuple(low), tuple(high)) for low, high in pair) for pair in crossings
        ]
        super().__init__(f"{code}: {f'step {step_id}: ' if step_id else ''}{message}")


class Measurement(Contract):
    valid: Literal[True]
    solids: Count
    faces: Count
    volume_mm3: Positive
    area_mm2: Positive
    centroid_mm: Vec3
    bounds: Bounds


class Deviation(Contract):
    volume_relative: Finite
    area_relative: Finite
    centroid_mm: Finite
    bounds_mm: Finite


class Artifact(Contract):
    role: Literal["step", "brep"]
    file: Literal["part.step", "part.brep"]
    sha256: Digest
    size_bytes: Count
    measured: Measurement
    deviation: Deviation


class RoundCorners(Contract):
    """The sharpest radius on the patches where the rounds of one fillet meet.

    Far below radius_mm the corner may be crumpled, or be a rightly tight place between an inner and
    an outer corner. Look at it; VES cannot tell the two apart.
    """

    step: str
    radius_mm: Positive
    sharpest_corner_mm: Positive


class RecessDepth(Contract):
    """A recess is depth_mm deep straight in. Square to a slanted skin it is less.

    square_depth_mm is the depth square to the skin where the floor slants most.
    """

    step: str
    depth_mm: Positive
    steepest_slant_rad: Annotated[float, Field(ge=0, le=math.pi / 2)]
    square_depth_mm: Annotated[float, Field(ge=0)]


class BeadShape(Contract):
    """top_width_mm is the width left at the top. Where the skin slants, a wall is steeper or
    flatter against the skin by up to steepest_slant_rad.
    """

    step: str
    direction: Literal["out", "in"]
    height_mm: Positive
    top_width_mm: Positive
    steepest_slant_rad: Annotated[float, Field(ge=0, le=math.pi / 2)]


class CreaseLineShape(Contract):
    """deepest_mm is the most that the hollow takes away, measured straight in.

    follows_skin is false where the hollow crosses a line at which the skin bends. Its walls are
    straight there, and beside its bottom it can be several mm deeper or shallower than stated.
    largest_error_mm is the most by which it is, at the places measured.
    """

    step: str
    depth_mm: Positive
    deepest_mm: Positive
    largest_error_mm: NonNegative
    length_mm: Positive
    follows_skin: bool


class SheetShape(Contract):
    """largest_error_mm is the most by which the height differs from the stated one, at the places
    measured. The thicknesses are square to the sheet. smallest_radius_mm is the tightest bend of
    the drawn side, None if it is flat. Places are in the placement's plane.
    """

    step: str
    largest_error_mm: NonNegative
    largest_error_at_mm: tuple[Finite, Finite] | None = None
    # What the step took for granted because the recipe does not say otherwise.
    assumptions: list[str] = []
    thinnest_mm: Positive
    thickest_mm: Positive
    smallest_radius_mm: Positive | None
    smallest_radius_at_mm: tuple[Finite, Finite] | None
    grid_mm: Positive


class CreaseRadius(Contract):
    """The sharpest radius found along a crease that a loft builds from `corner` segments.

    crease counts the corners of a section from 0. asked_mm is the radius asked for at that place.
    The loft only passes near the asked radius, most of all between two sections.
    """

    step: str
    crease: Annotated[int, Field(ge=0)]
    asked_mm: Positive
    sharpest_mm: Positive
    sharpest_at_mm: Vec3


class BooleanRetry(Contract):
    """The kernel's first result of this step was refused. The one used treats faces and edges
    closer than tolerance_mm as touching, and passed the same checks.
    """

    step: str
    tolerance_mm: Positive


class CadReport(Contract):
    schema_version: Literal["ves.cad.report.v1"] = REPORT_VERSION
    status: Literal["pass"] = "pass"
    recipe_digest: Digest
    purpose: Purpose
    build123d: str
    kernel: str
    memory_limit_bytes: int | None
    tolerances: dict[str, float]
    measured: Measurement
    rounds: list[RoundCorners] = Field(default_factory=list)
    recesses: list[RecessDepth] = Field(default_factory=list)
    creases: list[CreaseRadius] = Field(default_factory=list)
    beads: list[BeadShape] = Field(default_factory=list)
    crease_lines: list[CreaseLineShape] = Field(default_factory=list)
    sheets: list[SheetShape] = Field(default_factory=list)
    # Steps that needed a second try.
    retries: list[BooleanRetry] = Field(default_factory=list)
    artifacts: Annotated[list[Artifact], Field(min_length=2, max_length=2)]


def part_provenance(recipe: Recipe) -> str:
    """Names the exact recipe, so equal text means that a part was built from the same one.

    Synthetic parts get no label, because that would change the text of parts already stored.
    """
    label = PRELIMINARY_LABEL if recipe.purpose == "preliminary_test" else ""
    return f"{label}{recipe.provenance} Recipe {recipe_digest(recipe)}."


def part_definition(recipe: Recipe, report: CadReport) -> PartDefinition:
    """Map a verified run onto the shared part contract. Mass stays unknown: no material yet."""
    return PartDefinition(
        part_id=recipe.part_id,
        revision=recipe.revision,
        slug=recipe.slug,
        family=recipe.family,
        generator="ves.cad.recipe",
        generator_version=f"{RECIPE_VERSION} build123d {report.build123d}",
        parameters=recipe.parameters,
        geometry_kind="cad",
        artifacts=[SourceArtifact(role=a.role, artifact_id=a.sha256) for a in report.artifacts],
        bounds=report.measured.bounds,
        unknown_reasons={"mass_kg": "No material density is assigned to this part"},
        sockets=recipe.sockets,
        provenance=part_provenance(recipe),
    )
